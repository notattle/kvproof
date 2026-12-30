"""Runs the same requests with vLLM's own block manager, or with NoTattle's: `compare.py own|notattle OUT`.

`compare.py check OWN NOTATTLE` compares the two runs and prints a table.
"""

import json
import os
import random
import statistics
import sys
import time

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

from vllm import LLM, SamplingParams
from vllm.inputs import TokensPrompt

from overlap import ASYNC

USERS = ("ana", "ben", "cat", "dan")
ROUNDS = 5


def requests():
    """32 requests of 4 users. Ben sends the same long beginning as Ana, and each request ends differently."""
    pick = random.Random(5)
    start = {user: [pick.randrange(1000, 40000) for _ in range(100)] for user in USERS}
    start["ben"] = start["ana"]
    return [
        (USERS[i % 4], start[USERS[i % 4]] + [pick.randrange(1000, 40000) for _ in range(5 + i)]) for i in range(32)
    ]


def check(own, ours):
    own, ours = json.load(open(own)), json.load(open(ours))
    for a, b in zip(own, ours, strict=True):
        assert a["tokens"] == b["tokens"], "other tokens"
    again = all(one["tokens"] == own[i % 2]["tokens"] for i, one in enumerate(own))
    print(f"{len(ours)} rounds of 32 requests at once, temperature 0: the same tokens in all rounds")
    print(f"vLLM alone gives the same tokens each time: {'yes' if again else 'no'}")
    rows = []
    for rounds in (own, ours):
        steps = sorted(step * 1000 for one in rounds for step in one["steps"])
        rows.append([statistics.median(steps), steps[int(len(steps) * 0.99)], statistics.fmean(steps)] + [
            2048 / statistics.median(one["seconds"] for one in rounds if one["cache"] == part) for part in ("empty", "filled")
        ])
    for part in ("empty", "filled"):
        for name, rounds in (("vLLM's own", own), ("NoTattle", ours)):
            chosen = [one for one in rounds if one["cache"] == part]
            # The first request of each user comes first, and the others can wait for it.
            first = [t * 1000 for one in chosen for t in one["first"][:4]]
            rest = [t * 1000 for one in chosen for t in one["first"][4:]]
            print(f"{part} cache, {name}: {statistics.median(sum(one['reused']) for one in chosen):.0f} tokens reused, "
                  f"first token after {statistics.median(first):.0f} ms (first request of a user), "
                  f"{statistics.median(rest):.0f} ms (the others, slowest {max(rest):.0f} ms), "
                  f"seconds {[round(one['seconds'], 2) for one in chosen]}")
    names = ("scheduler time per step, median (ms)", "scheduler time, slowest 1% from (ms)", "scheduler time per step, mean (ms)",
             "tokens per second, empty cache", "tokens per second, filled cache")
    print(f"| {'':36} | vLLM's own | NoTattle | difference |")
    print(f"|{'-' * 38}|------------|----------|------------|")
    for k, name in enumerate(names):
        a, b = rows[0][k], rows[1][k]
        change = f"{b - a:+.3f} ms" if k < 3 else f"{(b / a - 1) * 100:+.1f}%"
        print(f"| {name:36} | {a:10.3f} | {b:8.3f} | {change:>10} |")


def run(which, out):
    extra = {}
    if which == "notattle":
        from notattle_vllm import NoTattleScheduler

        extra["scheduler_cls"] = NoTattleScheduler
    llm = LLM(
        model="/opt/smol", dtype="float32", max_model_len=1024, block_size=32, max_num_seqs=32, seed=0,
        enable_prefix_caching=True, disable_log_stats=False, async_scheduling=ASYNC, **extra,
    )
    scheduler = llm.llm_engine.engine_core.engine_core.scheduler
    # The time that the scheduler needs for one step, with everything that it asks a block manager.
    steps, spent = [], [0.0]
    schedule, update = scheduler.schedule, scheduler.update_from_output

    def timed_schedule(*args, **kwargs):
        start = time.perf_counter()
        result = schedule(*args, **kwargs)
        spent[0] = time.perf_counter() - start
        return result

    def timed_update(*args, **kwargs):
        start = time.perf_counter()
        result = update(*args, **kwargs)
        steps.append(spent[0] + time.perf_counter() - start)
        return result

    scheduler.schedule, scheduler.update_from_output = timed_schedule, timed_update
    params = SamplingParams(temperature=0, max_tokens=64, ignore_eos=True)
    rounds = []
    for _ in range(ROUNDS):
        llm.reset_prefix_cache()
        # The first round of requests fills the cache, and the second one finds it filled.
        for part in ("empty", "filled"):
            steps.clear()
            prompts = [TokensPrompt(prompt_token_ids=tokens, cache_salt=user) for user, tokens in requests()]
            start = time.perf_counter()
            answers = llm.generate(prompts, params, use_tqdm=False)
            rounds.append({
                "cache": part,
                "seconds": time.perf_counter() - start,
                "tokens": [list(answer.outputs[0].token_ids) for answer in answers],
                "reused": [answer.num_cached_tokens for answer in answers],
                "first": [answer.metrics.first_token_latency for answer in answers],
                "steps": list(steps),
            })
    print(which, "scheduler:", type(scheduler).__name__, "manager:", type(scheduler.kv_cache_manager).__name__)
    json.dump(rounds, open(out, "w"))


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check(*sys.argv[2:])
    else:
        run(*sys.argv[1:])
