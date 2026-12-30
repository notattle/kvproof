"""Watches the real cache memory while vLLM runs with NoTattle: `memory.py MODEL`. It works on a CPU and on a GPU.

- Writes: a step may change only the blocks of its own new tokens, and nothing changes after its end.
- Reads: before each step of one request, every block that the request does not have is filled with NaN
  ("not a number"). A model that reads one of them gives other answers.
"""

import os
import sys

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

import torch
from vllm import LLM, SamplingParams
from vllm.inputs import TokensPrompt

from compare import requests
from notattle_vllm import NoTattleScheduler

# So few blocks that vLLM has to remove old ones, and to stop some requests and start them again.
BLOCKS = 80
SIZE = 32
GPU = torch.cuda.is_available()
# Request number: the step in which its cancel arrives.
CANCELS = {2: 0, 8: 1, 15: 5, 21: 30}


class Memory:
    """The memory of vLLM's cache, seen as blocks."""

    def __init__(self, runner):
        self.views = list(runner.kv_caches)
        for view in self.views:
            assert view.shape[0] == BLOCKS, f"a layer's cache has the shape {tuple(view.shape)}"
        self.side = torch.cuda.Stream() if GPU else None
        words = self.views[0][0].numel() * self.views[0].element_size() // 4
        pick = torch.Generator().manual_seed(1)
        self.weights = torch.randint(1, 2**31, (words,), generator=pick, dtype=torch.int64).to(self.views[0].device) * 2 + 1

    def _sums(self) -> torch.Tensor:
        parts = []
        for view in self.views:
            raw = view.reshape(BLOCKS, -1).contiguous().view(torch.int32)
            # Few blocks at a time, because the sums need eight bytes for each four.
            parts.append(torch.cat([(some.long() * self.weights).sum(1) for some in raw.split(16)]))
        return torch.stack(parts, 1)

    def now(self) -> torch.Tensor:
        """A sum for each block and layer. On a GPU it does not wait for work that is still in the queue."""
        if not GPU:
            return self._sums()
        with torch.cuda.stream(self.side):
            sums = self._sums()
        self.side.synchronize()
        return sums

    def settled(self) -> torch.Tensor:
        """The same, after all work in the queue."""
        if GPU:
            torch.cuda.synchronize()
        return self.now()

    @staticmethod
    def changed(before: torch.Tensor, after: torch.Tensor) -> set[int]:
        return set((before != after).any(1).nonzero().flatten().tolist())

    @torch.inference_mode()
    def write(self, block: int) -> None:
        self.views[-1][block, ..., :1] += 1


class Writes:
    """Compares the memory before and after each step."""

    def __init__(self, memory: Memory):
        self.memory, self.last, self.wrong = memory, None, []
        self.steps = self.written = self.own = self.late = 0

    def before(self, own: set[int], new: set[int]) -> None:
        self.start, self.may = self.memory.settled(), new
        if self.last is not None:
            self.late += len(self.memory.changed(self.last, self.start) - {0})

    def after(self) -> None:
        end = self.memory.now()
        self.last = self.memory.settled()
        self.late += len(self.memory.changed(end, self.last) - {0})
        # vLLM uses its block 0 as a place for padding, and our manager never gives it to a request.
        changed = self.memory.changed(self.start, self.last) - {0}
        self.wrong += sorted(changed - self.may)
        self.steps, self.written, self.own = self.steps + 1, self.written + len(changed), self.own + len(self.may)


class Reads:
    """Hides all blocks that the request of this step does not have."""

    def __init__(self, memory: Memory):
        self.memory, self.hidden, self.steps = memory, 0, 0

    @torch.inference_mode()
    def before(self, own: set[int], new: set[int]) -> None:
        self.others = torch.tensor([n for n in range(1, BLOCKS) if n not in own], device=self.memory.weights.device)
        self.saved = [view[self.others].clone() for view in self.memory.views]
        for view in self.memory.views:
            view[self.others] = float("nan")
        self.steps, self.hidden = self.steps + 1, self.hidden + len(self.others)

    @torch.inference_mode()
    def after(self) -> None:
        for view, saved in zip(self.memory.views, self.saved, strict=True):
            view[self.others] = saved


def main(model: str) -> None:
    llm = LLM(
        model=model, dtype="float32", max_model_len=1024, block_size=SIZE, max_num_seqs=32, seed=0,
        num_gpu_blocks_override=BLOCKS, enable_prefix_caching=True, async_scheduling=False, scheduler_cls=NoTattleScheduler,
    )
    engine = llm.llm_engine
    core = engine.engine_core.engine_core
    scheduler, cache = core.scheduler, core.scheduler.kv_cache_manager
    memory = Memory(core.model_executor.driver_worker.worker.model_runner)
    schedule, update, execute = scheduler.schedule, scheduler.update_from_output, core.model_executor.execute_model
    watch, cancels, numbers, step, restarts = None, {}, {}, [0], [0]

    def watched_schedule(*args, **kwargs):
        output = schedule(*args, **kwargs)
        own, new = set(), set()
        for name, count in output.num_scheduled_tokens.items():
            blocks, end = cache.sent[name], scheduler.requests[name].num_computed_tokens
            own |= set(blocks)
            new |= set(blocks[(end - count) // SIZE : -(-end // SIZE)])
        restarts[0] = max(restarts[0], sum(request.num_preemptions for request in scheduler.requests.values()))
        if watch and own:
            watch.before(own, new)
        return output

    def watched_execute(*args, **kwargs):
        result = execute(*args, **kwargs)
        # These cancels come in while the model computes, on the way that vLLM's own server uses.
        for name, request in scheduler.requests.items():
            if cancels.get(numbers.get(tuple(request.prompt_token_ids))) == step[0]:
                core.aborts_queue.put_nowait([name])
        step[0] += 1
        return result

    def watched_update(output, result):
        if watch and output.num_scheduled_tokens:
            watch.after()
        return update(output, result)

    scheduler.schedule, scheduler.update_from_output = watched_schedule, watched_update
    core.model_executor.execute_model = watched_execute
    params = SamplingParams(temperature=0, max_tokens=64, ignore_eos=True)
    every = requests()

    def run(which, stop=None) -> dict[int, list[int]]:
        cancels.clear()
        cancels.update(stop or {})
        numbers.clear()
        numbers.update({tuple(every[n][1]): n for n in which})
        step[0], texts = 0, {}
        for n in which:
            user, tokens = every[n]
            engine.add_request(str(n), TokensPrompt(prompt_token_ids=tokens, cache_salt=user), params)
        for _ in range(3000):
            for answer in engine.step():
                texts[int(answer.request_id)] = list(answer.outputs[0].token_ids)
            engine.abort_request([str(n) for n, at in cancels.items() if at < step[0]])
            if not engine.has_unfinished_requests():
                return texts
        raise AssertionError("requests hang")

    def one_by_one(which) -> dict[int, list[int]]:
        return {n: run([n])[n] for n in which}

    print(f"memory: {BLOCKS} blocks of {SIZE} tokens on {torch.cuda.get_device_name() if GPU else 'a CPU'}")
    watch = Writes(memory)
    run(range(32), CANCELS)
    run(range(32))
    print(f"memory: writes: {watch.steps} steps with up to 32 requests changed {watch.written} blocks, "
          f"{len(watch.wrong)} of them outside the blocks for their new tokens")
    print(f"memory: writes: {watch.late} blocks changed after the end of a step. vLLM had to stop and restart {restarts[0]} of the requests that ran together")
    assert not watch.wrong and not watch.late
    assert watch.steps > 60 and restarts[0] > 0 and watch.written > 0.9 * watch.own, (watch.written, watch.own)

    # The test has to notice a wrong write, and on a GPU also one that comes after the end.
    watch.before({5}, {5})
    memory.write(7)
    watch.after()
    assert watch.wrong == [7], "the test does not notice a write into another block"
    if GPU:
        watch.before({5}, {5})
        slow = torch.ones(6000, 6000, device="cuda")
        for _ in range(40):
            slow = slow @ slow * 1e-4
        memory.write(9)
        watch.after()
        assert watch.late == 1, "the test does not notice a write after the end"
    print("memory: the test notices a write into another block" + (", and one after the end of a step" if GPU else ""))

    # One request at a time, once as usual and once with everything else hidden.
    some = range(0, 32, 3)
    answers = []
    for watch in (None, reads := Reads(memory)):
        llm.reset_prefix_cache()
        answers.append(one_by_one(some))
    same = sum(answers[0][n] == answers[1][n] for n in some)
    print(f"memory: reads: {same} of {len(some)} answers stay the same with {reads.hidden // reads.steps} of {BLOCKS - 1} blocks hidden in each step")
    assert same == len(some) and reads.steps > 60

    # The test has to notice a wrong read: here it also hides one block of the request itself.
    watch = Reads(memory)
    hide = watch.before
    watch.before = lambda own, new: hide(own - {min(own)}, new)
    llm.reset_prefix_cache()
    broken = one_by_one(some)
    assert all(broken[n] != answers[0][n] for n in some), "the test does not notice a read of a hidden block"
    print("memory: the test notices a read of a hidden block")
    print("memory.py: all tests passed")


if __name__ == "__main__":
    main(sys.argv[1])
