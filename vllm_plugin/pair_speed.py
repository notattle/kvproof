"""Speed of two `vllm serve` that share the work, as they come and with NoTattle: `pair_speed.py MODEL own|notattle OUT`.

`speed.py check OUT...` prints the table. The requests are those of speed.py.
"""

import json
import statistics
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from pair import ASK, RECEIVER, SENDER, Pair, received
from speed import ANSWER, QUICK, ROUNDS, SIZES, requests


def one(job: tuple[str, list[int]], length: int) -> tuple[float, int]:
    """The seconds to the first token, and how many tokens the receiver had saved itself."""
    user, tokens = job
    body = {"model": "model", "prompt": tokens, "temperature": 0, "cache_salt": user, "ignore_eos": True}
    start = time.perf_counter()
    message = json.load(post(SENDER, {**body, "max_tokens": 1, "kv_transfer_params": ASK}))["kv_transfer_params"]
    stream = {"stream": True, "stream_options": {"include_usage": True}}
    first, usage = None, None
    with post(RECEIVER, {**body, **stream, "max_tokens": length, "kv_transfer_params": message}) as answer:
        for line in answer:
            if line.startswith(b"data: {"):
                first = first or time.perf_counter() - start
                usage = json.loads(line[6:]).get("usage") or usage
    assert usage["completion_tokens"] == length, usage
    return first, (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0


def post(port: int, body: dict):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    return urllib.request.urlopen(request, timeout=300)


def run(setting: str, out: str) -> None:
    more = ("--max-num-seqs", "64", "--dtype", "float32" if QUICK else "float16", "--gpu-memory-utilization", "0.85")
    rounds = []
    with tempfile.TemporaryDirectory() as folder:
        pair = Pair(folder, setting, setting == "notattle", (SENDER, RECEIVER), more)
        try:
            # Round 0 warms up with short answers, and does not count.
            for turn in range(ROUNDS + 1):
                length = ANSWER if turn else 8
                for count in SIZES:
                    jobs = requests(count, turn)
                    for cache in ("empty", "filled"):
                        before, start = received(), time.perf_counter()
                        with ThreadPoolExecutor(count) as pool:
                            answers = list(pool.map(lambda job, length=length: one(job, length), jobs))
                        seconds = time.perf_counter() - start
                        assert received() > before, "no context came from the sender"
                        rounds.append({
                            "turn": turn, "count": count, "cache": cache, "speed": count * length / seconds,
                            "first": statistics.median(first for first, _ in answers) * 1000,
                            "reused": sum(saved for _, saved in answers),
                        })
        except BaseException:
            print(pair.logs(), file=sys.stderr)
            raise
        finally:
            pair.close()
    with open(out, "w") as file:
        json.dump({"setting": setting, "each": ROUNDS, "rounds": [one for one in rounds if one["turn"]]}, file)


if __name__ == "__main__":
    run(*sys.argv[2:])
