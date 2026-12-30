"""Speed of vLLM on a GPU in three settings: `speed.py MODEL SETTING OUT`, and `speed.py check OUT...` for the table.

The settings: `async` is vLLM as it comes, `sync` is vLLM with --no-async-scheduling, and `notattle` is ours,
which needs --no-async-scheduling. The engine runs in a process of its own, as in `vllm serve`.
"""

import json
import os
import random
import statistics
import sys
import time

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

# A quick run only shows that this file works. Its numbers mean nothing.
QUICK = "NOTATTLE_QUICK" in os.environ
ROUNDS = 1 if QUICK else int(os.environ.get("NOTATTLE_ROUNDS", 5))
# How many requests run at once.
SIZES = (1, 4) if QUICK else (1, 16, 64)
ANSWER = 8 if QUICK else 128


def requests(count: int, turn: int) -> list[tuple[str, list[int]]]:
    """Chats of 8 users. The requests of one user share a beginning of 400 tokens, and end with 100 of their own."""
    pick = random.Random(1000 * count + turn)
    start = [[pick.randrange(1000, 40000) for _ in range(400)] for _ in range(8)]
    return [(f"user-{i % 8}", start[i % 8] + [pick.randrange(1000, 40000) for _ in range(100)]) for i in range(count)]


def run(model: str, setting: str, out: str) -> None:
    from vllm import LLM, SamplingParams
    from vllm.inputs import TokensPrompt

    extra = {"scheduler_cls": "notattle_vllm.NoTattleScheduler"} if setting == "notattle" else {}
    llm = LLM(
        model=model, max_model_len=2048, max_num_seqs=64, seed=0, enable_prefix_caching=True, disable_log_stats=False,
        async_scheduling=setting == "async", dtype="float32" if QUICK else "auto", **extra,
    )
    rounds = []
    # Round 0 warms up with short answers, and does not count.
    for turn in range(ROUNDS + 1):
        length = ANSWER if turn else 8
        params = SamplingParams(temperature=0, max_tokens=length, ignore_eos=True)
        for count in SIZES:
            prompts = [TokensPrompt(prompt_token_ids=tokens, cache_salt=user) for user, tokens in requests(count, turn)]
            for cache in ("empty", "filled"):
                start = time.perf_counter()
                answers = llm.generate(prompts, params, use_tqdm=False)
                seconds = time.perf_counter() - start
                assert all(len(answer.outputs[0].token_ids) == length for answer in answers)
                rounds.append({
                    "turn": turn, "count": count, "cache": cache, "speed": count * length / seconds,
                    "first": statistics.median(answer.metrics.first_token_latency for answer in answers) * 1000,
                    "reused": sum(answer.num_cached_tokens for answer in answers),
                })
    json.dump({"setting": setting, "each": ROUNDS, "rounds": [one for one in rounds if one["turn"]]}, open(out, "w"))


def check(files: list[str]) -> None:
    runs = [json.load(open(file)) for file in files]
    settings = ("async", "sync", "notattle")
    count_of = {setting: sum(one["setting"] == setting for one in runs) for setting in settings}
    print(f"Runs: {count_of}, with {runs[0]['each']} rounds each. The range is from the slowest to the fastest run.")
    print("| Requests at once, cache | Value | vLLM as it comes | vLLM without async | NoTattle | NoTattle to vLLM without async | NoTattle to vLLM as it comes |")
    print("|---|---|---|---|---|---|---|")
    for count in SIZES:
        for cache in ("empty", "filled"):
            for value, name in (("speed", "tokens per second"), ("first", "first token, ms"), ("reused", "tokens reused")):
                cells, middle = [], {}
                for setting in settings:
                    each = [
                        statistics.median(r[value] for r in one["rounds"] if (r["count"], r["cache"]) == (count, cache))
                        for one in runs if one["setting"] == setting
                    ]
                    middle[setting] = statistics.median(each)
                    cells.append(f"{middle[setting]:.0f} ({min(each):.0f} to {max(each):.0f})")
                for other in ("sync", "async"):
                    cells.append(f"{(middle['notattle'] / middle[other] - 1) * 100:+.1f}%" if middle[other] else "")
                print(f"| {count}, {cache} | {name} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check(sys.argv[2:])
    else:
        run(*sys.argv[1:])
