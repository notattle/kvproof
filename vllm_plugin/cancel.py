"""32 requests of 4 users at once, some cancelled while the model computes: `cancel.py own|notattle OUT`.

`cancel.py check OWN NOTATTLE` compares the two runs.
"""

import json
import os
import sys
from collections import Counter

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

# Request number: the step during which its cancel arrives. The first ones arrive during their first step.
CANCELS = {2: 0, 5: 0, 8: 1, 15: 2, 16: 9, 21: 20, 27: 33, 30: 50}


class Ledger:
    """Checks the manager's answers apart from it: who wrote each block last, and which blocks a running step uses."""

    def __init__(self, manager):
        self.writer, self.reused, self.running, self.blocks, self.names = {}, Counter(), {}, {}, {}
        start, grow, begin, end = manager.start, manager.grow, manager.begin, manager.end

        def check_start(user, public, tokens, most, count, reserve):
            ticket, reused, given = start(user, public, tokens, most, count, reserve)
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

        def check_begin(steps):
            jobs = begin(steps)
            for job, (ticket, _, _) in zip(jobs, steps, strict=True):
                self.running[job] = list(self.blocks[ticket])
            return jobs

        def check_end(jobs, well):
            for job in jobs:
                del self.running[job]
            end(jobs, well)

        manager.start, manager.grow, manager.begin, manager.end = check_start, check_grow, check_begin, check_end

    def give(self, ticket, given):
        busy = {block for blocks in self.running.values() for block in blocks}
        assert not busy & set(given), "a block of a running step was given away"
        for block in given:
            self.writer[block] = self.names[ticket]
        self.blocks[ticket] += given


def run(which, out):
    from vllm import LLM, SamplingParams
    from vllm.inputs import TokensPrompt

    from compare import requests

    extra = {}
    if which == "notattle":
        from notattle_vllm import NoTattleScheduler

        extra["scheduler_cls"] = NoTattleScheduler
    llm = LLM(
        model="/opt/smol", dtype="float32", max_model_len=1024, block_size=32, max_num_seqs=32, seed=0,
        enable_prefix_caching=True, disable_log_stats=False, async_scheduling=False, **extra,
    )
    engine = llm.llm_engine
    core = engine.engine_core.engine_core
    manager = getattr(core.scheduler.kv_cache_manager, "manager", None)
    ledger = Ledger(manager) if manager else None
    params = SamplingParams(temperature=0, max_tokens=64, ignore_eos=True)
    every = requests()

    def part(numbers, cancels):
        names, texts, reused, late = {}, {}, {}, []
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
        while engine.has_unfinished_requests():
            before = len(late)
            for answer in engine.step():
                number = names[answer.request_id]
                texts[number] = list(answer.outputs[0].token_ids)
                reused[number] = answer.num_cached_tokens
            engine.abort_request([name for name, number in names.items() if number in late[before:]])
        core.model_executor.execute_model = execute
        assert sorted(late) == sorted(cancels), f"cancelled {late}"
        return {"texts": texts, "reused": reused}

    parts = [part([i for i in range(32) if every[i][0] == "ana"], {}), part(range(32), CANCELS), part(range(32), {})]
    if ledger:
        cache = core.scheduler.kv_cache_manager
        assert manager.idle() == cache.total and not cache.held, "a block is still reserved"
        print(f"notattle: blocks reused by each user: {dict(ledger.reused)}")
        print("notattle: each reused block was written for the same user, no block of a running step was given away,")
        print(f"          and after the last request all {cache.total} blocks are free again")
    json.dump(parts, open(out, "w"))


def check(own, ours):
    own, ours = json.load(open(own)), json.load(open(ours))
    for name, a, b in zip(("only Ana", "all, 8 cancelled", "all again"), own, ours, strict=True):
        whole = [n for n in b["texts"] if len(b["texts"][n]) == 64]
        same = [n for n in whole if a["texts"][n] == b["texts"][n]]
        print(f"{name}: {len(whole)} whole answers, {len(same)} with the same tokens as with vLLM's own manager")
        assert whole == same and len(whole) == {"only Ana": 8, "all, 8 cancelled": 24, "all again": 32}[name]
    first = ours[1]["reused"]
    ana, ben = ([first[str(n)] for n in range(user, 32, 4) if str(n) in first] for user in (0, 1))
    print(f"after only Ana's requests, tokens reused by Ana: {ana}, by Ben, who sends the same beginning: {ben}")
    assert min(ana) > 0 and max(ben) == 0


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check(*sys.argv[2:])
    else:
        run(*sys.argv[1:])
