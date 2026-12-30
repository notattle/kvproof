"""Watches the real cache memory while vLLM runs with NoTattle: `memory.py MODEL`. It works on a CPU and on a GPU.

- Writes: a step may change only the blocks of its own new tokens, and nothing changes after its end. No step may
  write to a block that a running step of another request still uses.
- Reads: before each step of one request, every block that the request does not have is filled with NaN
  ("not a number"). A model that reads one of them gives other answers.
"""

import os
import sys
from collections import deque

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

import torch
from vllm import LLM, SamplingParams
from vllm.inputs import TokensPrompt

from compare import requests
from notattle_vllm import NoTattleScheduler
from overlap import ASYNC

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
    """Compares the memory at the end of each step with the memory at the end of the step before it.

    vLLM can start a step before the last one ended. So a block may change if one of the steps that ran in between
    writes its new tokens there. While no step runs, nothing may change.
    """

    def __init__(self, memory: Memory):
        self.memory, self.last, self.running, self.wrong = memory, None, deque(), []
        self.steps = self.written = self.own = self.late = self.early = self.overlaps = 0

    def before(self, own: dict[int, set[int]], new: dict[int, set[int]]) -> None:
        """A step was planned. `own` has the blocks of each request in it, by its ticket, and `new` those for its new tokens."""
        if not self.running:
            start = self.memory.settled()
            if self.last is not None:
                self.late += len(self.memory.changed(self.last, start) - {0})
            self.last = start
        # No step may write to a block that a running step of another request still uses.
        for ticket, blocks in new.items():
            self.early += sum(len(blocks & used) for step, _ in self.running for other, used in step.items() if other != ticket)
        self.overlaps += any(set(own) & set(step) for step, _ in self.running)
        self.running.append((own, set().union(*new.values())))

    def after(self) -> None:
        """The oldest step ended."""
        may = set().union(*(blocks for _, blocks in self.running))
        _, blocks = self.running.popleft()
        end = self.memory.now()
        # vLLM uses its block 0 as a place for padding, and our manager never gives it to a request.
        changed = self.memory.changed(self.last, end) - {0}
        if not self.running:
            self.last = self.memory.settled()
            self.late += len(self.memory.changed(end, self.last) - {0})
            changed |= self.memory.changed(end, self.last) - {0}
        else:
            self.last = end
        self.wrong += sorted(changed - may)
        self.steps, self.written, self.own = self.steps + 1, self.written + len(changed), self.own + len(blocks)


class Reads:
    """Hides all blocks that the request of this step does not have."""

    def __init__(self, memory: Memory):
        self.memory, self.shown, self.running = memory, set(range(BLOCKS)), 0
        self.hidden = self.steps = 0
        self.saved = [view.clone() for view in memory.views]

    def _list(self, blocks: set[int]) -> torch.Tensor:
        return torch.tensor(sorted(blocks), dtype=torch.long, device=self.memory.weights.device)

    @torch.inference_mode()
    def show(self, blocks: set[int]) -> None:
        back, away = self._list(blocks - self.shown), self._list(self.shown - blocks)
        hidden = self._list(set(range(BLOCKS)) - blocks)
        for view, saved in zip(self.memory.views, self.saved, strict=True):
            view[back] = saved[back]
            saved[away] = view[away]
            # Before each step again, because a step could have written to them.
            view[hidden] = float("nan")
        self.shown = set(blocks)

    def before(self, own: dict[int, set[int]], new: dict[int, set[int]]) -> None:
        self.show({0}.union(*own.values()))
        self.running, self.steps, self.hidden = self.running + 1, self.steps + 1, self.hidden + BLOCKS - len(self.shown)

    def after(self) -> None:
        self.running -= 1
        if not self.running:
            self.show(set(range(BLOCKS)))


def early_end(scheduler, run) -> None:
    """Runs with a mistake: when a request stops, the adapter says that its running steps ended too."""
    cache = scheduler.kv_cache_manager
    free, end, ended = cache.free, cache.manager.end, set()

    def wrong_free(request) -> None:
        for output, jobs in scheduler._running_steps:
            names = list(output.num_scheduled_tokens)
            if request.request_id in names:
                job = jobs[names.index(request.request_id)]
                ended.add(job)
                end([job], True)
        free(request)

    cache.free = wrong_free
    cache.manager.end = lambda jobs, well: end([job for job in jobs if job not in ended], well)
    run()
    del cache.free, cache.manager.end


def main(model: str) -> None:
    llm = LLM(
        model=model, dtype="float32", max_model_len=1024, block_size=SIZE, max_num_seqs=32, seed=0,
        num_gpu_blocks_override=BLOCKS, enable_prefix_caching=True, async_scheduling=ASYNC, scheduler_cls=NoTattleScheduler,
    )
    engine = llm.llm_engine
    core = engine.engine_core.engine_core
    scheduler, cache = core.scheduler, core.scheduler.kv_cache_manager
    memory = Memory(core.model_executor.driver_worker.worker.model_runner)
    schedule, update, execute = scheduler.schedule, scheduler.update_from_output, core.model_executor.execute_model
    watch, cancels, numbers, step, restarts = None, {}, {}, [0], [0]

    def watched_schedule(*args, **kwargs):
        output = schedule(*args, **kwargs)
        own, new = {}, {}
        for name, count in output.num_scheduled_tokens.items():
            blocks, end, ticket = cache.sent[name], scheduler.requests[name].num_computed_tokens, cache.held[name].ticket
            own[ticket] = set(blocks)
            new[ticket] = set(blocks[(end - count) // SIZE : -(-end // SIZE)])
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
    together = run(range(32))
    print(f"memory: writes: {watch.steps} steps with up to 32 requests changed {watch.written} blocks, "
          f"{len(watch.wrong)} of them outside the blocks for their new tokens")
    print(f"memory: writes: {watch.late} blocks changed after the end of a step. vLLM had to stop and restart {restarts[0]} of the requests that ran together")
    print(f"memory: writes: in {watch.overlaps} steps, a request had two steps at once. {watch.early} blocks went to a new use too early")
    assert not watch.wrong and not watch.late and not watch.early
    assert (watch.overlaps > 100) == ASYNC, watch.overlaps
    assert watch.steps > 60 and restarts[0] > 0 and watch.written > 0.9 * watch.own, (watch.written, watch.own)

    # The test has to notice a wrong write, and on a GPU also one that comes after the end.
    five = {0: {5}}
    watch.before(five, five)
    memory.write(7)
    watch.after()
    assert watch.wrong == [7], "the test does not notice a write into another block"
    if GPU:
        watch.before(five, five)
        slow = torch.ones(6000, 6000, device="cuda")
        for _ in range(40):
            slow = slow @ slow * 1e-4
        memory.write(9)
        watch.after()
        assert watch.late == 1, "the test does not notice a write after the end"
    if ASYNC:
        # The same while the next step already runs.
        watch.before(five, five)
        watch.before({1: {6}}, {1: {6}})
        watch.after()
        memory.write(5)
        watch.after()
        assert watch.wrong[-1:] == [5], "the test does not notice a write after the end of the first of two steps"
        early_end(scheduler, lambda: run(range(32), CANCELS))
        assert watch.early, "the test does not notice a block that went to a new use too early"
        print(f"memory: with a mistake in the adapter, {watch.early} blocks went to a new use while a step still used them, and the test notices it")
    print("memory: the test notices a write into another block" + (", and one after the end of a step" if GPU else ""))

    # One request at a time, once as usual and once with everything else hidden.
    some = range(0, 32, 3)
    answers = []
    for watch in (None, reads := Reads(memory)):
        llm.reset_prefix_cache()
        answers.append(one_by_one(some))
    alone = sum(answers[0][n] == together[n] for n in some)
    print(f"memory: {alone} of {len(some)} requests give the same answer alone and beside 31 others, with the restarts")
    # A GPU can add numbers in another order when other requests run beside a request. cancel.py looks at that.
    assert GPU or alone == len(some)
    same = sum(answers[0][n] == answers[1][n] for n in some)
    print(f"memory: reads: {same} of {len(some)} answers stay the same with {reads.hidden // reads.steps} of {BLOCKS - 1} blocks hidden in each step")
    assert same == len(some) and reads.steps > 60

    # The test has to notice a wrong read: here it also hides one block of the request itself.
    watch = Reads(memory)
    hide = watch.before
    watch.before = lambda own, new: hide({ticket: blocks - {min(blocks)} for ticket, blocks in own.items()}, new)
    llm.reset_prefix_cache()
    broken = one_by_one(some)
    assert all(broken[n] != answers[0][n] for n in some), "the test does not notice a read of a hidden block"
    print("memory: the test notices a read of a hidden block")
    print("memory.py: all tests passed")


if __name__ == "__main__":
    main(sys.argv[1])
