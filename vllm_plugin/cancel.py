"""32 requests of 4 users at once, some cancelled while the model computes: `cancel.py own|notattle OUT`.

`cancel.py check OWN NOTATTLE` compares the two runs. On a CPU, all answers have to be equal. A GPU adds numbers in
another order when other requests run beside a request, so there vLLM can differ from itself. An answer may then
differ only where vLLM itself found two tokens almost equally likely.
"""

import json
import os
import sys
from collections import Counter, deque

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

# Request number: the step during which its cancel arrives. The first ones arrive during their first step.
CANCELS = {2: 0, 5: 0, 8: 1, 15: 2, 16: 9, 21: 20, 27: 33, 30: 50}
# The first request of each user, for which all others of that user wait.
FIRST = {0: 0, 1: 0, 2: 0, 3: 0}


class Ledger:
    """Checks the manager's answers apart from it: who wrote each block last, and which blocks a running step uses.

    A step runs from its plan to its results, whatever the adapter told the manager about it.
    """

    def __init__(self, scheduler):
        manager = scheduler.kv_cache_manager.manager
        self.writer, self.reused, self.running, self.blocks, self.names = {}, Counter(), deque(), {}, {}
        self.overlaps = 0
        start, grow = manager.start, manager.grow
        schedule, update = scheduler.schedule, scheduler.update_from_output

        def check_start(user, tokens, most, count, reserve):
            ticket, reused, given = start(user, tokens, most, count, reserve)
            for block in reused:
                assert self.writer[block] == user, f"{user} got a block of {self.writer[block]}"
            self.names[ticket] = user
            self.blocks[ticket] = list(reused)
            if given is not None:
                self.reused[user.decode()] += len(reused)
                self.give(ticket, given)
            return ticket, reused, given

        def check_grow(ticket, count, reserve):
            given = grow(ticket, count, reserve)
            if given is not None:
                self.give(ticket, given)
            return given

        def check_schedule(*args, **kwargs):
            output = schedule(*args, **kwargs)
            names = list(output.num_scheduled_tokens)
            self.overlaps += any(set(names) & set(step) for step in self.running)
            held = scheduler.kv_cache_manager.held
            self.running.append({name: list(self.blocks[held[name].ticket]) for name in names})
            return output

        def check_update(output, result):
            self.running.popleft()
            return update(output, result)

        manager.start, manager.grow = check_start, check_grow
        scheduler.schedule, scheduler.update_from_output = check_schedule, check_update

    def give(self, ticket, given):
        busy = {block for step in self.running for blocks in step.values() for block in blocks}
        assert not busy & set(given), "a block of a running step was given away"
        for block in given:
            self.writer[block] = self.names[ticket]
        self.blocks[ticket] += given


def run(which, out):
    import torch
    from vllm import LLM, SamplingParams
    from vllm.inputs import TokensPrompt

    from compare import requests
    from overlap import ASYNC

    extra = {}
    if which == "notattle":
        from notattle_vllm import NoTattleScheduler

        extra["scheduler_cls"] = NoTattleScheduler
    llm = LLM(
        model="/opt/smol", dtype="float32", max_model_len=1024, block_size=32, max_num_seqs=32, seed=0,
        enable_prefix_caching=True, disable_log_stats=False, async_scheduling=ASYNC, **extra,
    )
    engine = llm.llm_engine
    core = engine.engine_core.engine_core
    manager = getattr(core.scheduler.kv_cache_manager, "manager", None)
    ledger = Ledger(core.scheduler) if manager else None
    params = SamplingParams(temperature=0, max_tokens=64, ignore_eos=True, logprobs=5)
    every = requests()
    # Two users send the same long beginning, which takes several steps, because a step reads at most 128 tokens of it.
    long = [(user, (every[0][1] * 9)[:900] + [1000 + 10 * i]) for i in range(4) for user in ("ana", "ben")]

    def part(every, numbers, cancels):
        names, texts, likely, reused, late = {}, {}, {}, {}, []
        for number in numbers:
            user, tokens = every[number]
            names[f"{user}-{number}"] = number
            engine.add_request(f"{user}-{number}", TokensPrompt(prompt_token_ids=tokens, cache_salt=user), params)
        numbers_of = {tuple(every[number][1]): number for number in numbers}
        execute, step = core.model_executor.execute_model, [0]

        # The cancel comes in while the model computes, on the way that vLLM's own server uses.
        def execute_model(*args, **kwargs):
            result = execute(*args, **kwargs)
            for request_id, request in list(core.scheduler.requests.items()):
                if cancels.get(numbers_of[tuple(request.prompt_token_ids)]) == step[0]:
                    core.aborts_queue.put_nowait([request_id])
                    late.append(numbers_of[tuple(request.prompt_token_ids)])
            step[0] += 1
            return result

        core.model_executor.execute_model = execute_model
        rounds = 0
        while engine.has_unfinished_requests():
            rounds += 1
            assert rounds < 1000, f"requests hang: {sorted(set(numbers) - set(texts))}"
            before = len(late)
            for answer in engine.step():
                number = names[answer.request_id]
                texts[number] = list(answer.outputs[0].token_ids)
                likely[number] = [{token: one.logprob for token, one in top.items()} for top in answer.outputs[0].logprobs]
                reused[number] = answer.num_cached_tokens
            engine.abort_request([name for name, number in names.items() if number in late[before:]])
        core.model_executor.execute_model = execute
        assert sorted(late) == sorted(cancels), f"cancelled {late}"
        return {"texts": texts, "likely": likely, "reused": reused, "gpu": torch.cuda.is_available()}

    parts = [
        part(every, [i for i in range(32) if every[i][0] == "ana"], {}), part(every, range(32), CANCELS),
        part(every, range(32), {}),
    ]
    llm.reset_prefix_cache()
    parts.append(part(every, range(32), FIRST))
    llm.reset_prefix_cache()
    core.scheduler.scheduler_config.long_prefill_token_threshold = 128
    parts.append(part(long, range(len(long)), {}))
    if ledger:
        cache = core.scheduler.kv_cache_manager
        assert manager.idle() == cache.total and not cache.held, "a block is still reserved"
        print(f"notattle: blocks reused by each user: {dict(ledger.reused)}. A request had two steps at once in {ledger.overlaps} steps")
        assert (ledger.overlaps > 100) == ASYNC, ledger.overlaps
        print("notattle: each reused block was written for the same user, no block of a running step was given away,")
        print(f"          and after the last request all {cache.total} blocks are free again")
    json.dump(parts, open(out, "w"))


# How many answers of each part have to be whole.
WHOLE = {
    "only Ana": 8, "all, 8 cancelled": 24, "all again": 32, "the first of each user cancelled": 28, "a long beginning": 8,
}


# How far apart two tokens can be (the difference of their log probabilities) and still count as almost equal.
CLOSE = 0.01


def close(a, b, n):
    """At the first different token of request `n`, both runs found both tokens almost equally likely."""
    at = next(i for i, (one, other) in enumerate(zip(a["texts"][n], b["texts"][n], strict=True)) if one != other)
    tokens = str(a["texts"][n][at]), str(b["texts"][n][at])
    tops = a["likely"][n][at], b["likely"][n][at]
    return all(token in top for top in tops for token in tokens) and all(abs(top[tokens[0]] - top[tokens[1]]) <= CLOSE for top in tops)


def itself(own):
    """How often vLLM differs from itself: the same requests with a filled cache, and with an empty one."""
    a, b = own[2], own[3]
    whole = [n for n in b["texts"] if len(b["texts"][n]) == 64]
    different = [n for n in whole if a["texts"][n] != b["texts"][n]]
    print(f"vLLM's own manager, compared with itself: {len(different)} of {len(whole)} answers differ, "
          f"{sum(close(a, b, n) for n in different)} of them between two almost equal tokens")


def check(own, ours):
    own, ours = json.load(open(own)), json.load(open(ours))
    itself(own)
    for name, a, b in zip(WHOLE, own, ours, strict=True):
        whole = [n for n in b["texts"] if len(b["texts"][n]) == 64]
        same = [n for n in whole if a["texts"][n] == b["texts"][n]]
        print(f"{name}: {len(whole)} whole answers, {len(same)} with the same tokens as with vLLM's own manager")
        assert len(whole) == WHOLE[name]
        if b["gpu"]:
            different = [n for n in whole if n not in same]
            assert all(close(a, b, n) for n in different), f"other answers: {[n for n in different if not close(a, b, n)]}"
        else:
            assert whole == same
    first = ours[1]["reused"]
    ana, ben = ([first[str(n)] for n in range(user, 32, 4) if str(n) in first] for user in (0, 1))
    print(f"after only Ana's requests, tokens reused by Ana: {ana}, by Ben, who sends the same beginning: {ben}")
    # Ben's first request finds nothing of Ana's. His others wait for it, and reuse its blocks. The ledger
    # above checked for each reused block that the same user wrote it.
    assert min(ana) > 0 and ben[0] == 0 and min(ben[1:]) > 0
    late = ours[4]["reused"]
    print(f"a long beginning, tokens reused by Ana: {[late[str(n)] for n in range(0, 8, 2)]}, by Ben: {[late[str(n)] for n in range(1, 8, 2)]}")
    assert late["0"] == late["1"] == 0 and min(late[str(n)] for n in range(2, 8)) >= 896


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check(*sys.argv[2:])
    else:
        run(*sys.argv[1:])
