"""What can Ben find out from the time that an answer takes? `timing.py MODEL SETTING TRIALS [WORDS [QUESTION ...]]`.

Before each trial, a coin decides between two worlds, and Ben has to guess the side of the coin from one time:

- private: Ana sent the same private text as Ben, or she sent another one of the same length.
- together: the same, but Ana's request still runs.
- public: Ben's text starts with the public text, or with another one of the same length.
- busy: Ana gets a long answer at the moment, or nobody does.

Ben sees half of the trials with the side of the coin, and chooses the best limit between fast and slow. Then he guesses
the other half. If he learns nothing, he is right half of the time.

SETTING is `notattle`, `user` (plain vLLM, and each request has a cache_salt), `nobody` (plain vLLM without it) or `leak`
(NoTattle with a mistake that we make on purpose: the adapter gives all requests the same user). `check` runs a short
test with `leak` and `notattle`.
"""

import math
import os
import random
import signal
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if "NOTATTLE_LEAK" in os.environ:
    # vLLM loads this file in each of its processes, because the test starts it as `timing.py serve`.
    import overlap  # noqa: F401
    from notattle_vllm.scheduler import NoTattleCache

    NoTattleCache._user = staticmethod(lambda request: b"everybody")

WORDS = "apple bread cloud drums eagle flute grape house igloo juice koala lemon mango noble olive piano queen river stone tiger".split()
QUESTIONS = ("private", "together", "public", "busy")


def guesses(trials: list[tuple[bool, float]]) -> tuple[int, int]:
    """How often Ben is right in the second half, with the best limit for the first half."""
    first, second = trials[: len(trials) // 2], trials[len(trials) // 2 :]
    # A limit is in the middle between two times. On the edge of the slow ones, it fails if the machine gets a bit faster.
    times = sorted(seconds for _, seconds in first)
    limits = [times[0], *((one + two) / 2 for one, two in zip(times, times[1:]))]
    # `under` is what he guesses if the time is shorter than the limit.
    _, limit, under = max(
        (sum((side == under) == (seconds < limit) for side, seconds in first), limit, under)
        for limit in limits for under in (True, False)
    )
    return sum((side == under) == (seconds < limit) for side, seconds in second), len(second)


def span(right: int, count: int) -> tuple[float, float]:
    """The range that has the true share in 95 of 100 such tests (Wilson)."""
    share, z = right / count, 1.96
    middle, half = share + z * z / (2 * count), z * math.sqrt(share * (1 - share) / count + z * z / (4 * count * count))
    return (middle - half) / (1 + z * z / count), (middle + half) / (1 + z * z / count)


def measure(folder: str, setting: str, count: int, words: int, questions=QUESTIONS) -> dict[str, tuple[int, int]]:
    import web

    pick = random.Random(7)

    def text_of(pairs: list[str]) -> str:
        return "Text: " + " ".join(pairs)

    def some(length: int = words) -> str:
        return text_of([f"{pick.choice(WORDS)} {pick.randrange(1000)}" for _ in range(length // 2)])

    public_pairs = [f"{pick.choice(WORDS)} {pick.randrange(1000)}" for _ in range(words // 2)]
    public = text_of(public_pairs)
    path = Path(folder) / "public.txt"
    path.write_text(public)
    ours = setting in ("notattle", "leak")
    more = {"NOTATTLE_PUBLIC": str(path)} if ours else {}
    usual = web.VLLM
    if setting == "leak":
        web.VLLM, more["NOTATTLE_LEAK"] = [sys.executable, __file__], "1"
    process, log = web.start(folder, setting, web.PORT, ["--max-model-len", "8192", *(web.OURS if ours else [])], **more)
    web.VLLM = usual
    names = iter(range(10**9))

    def ask(user: str, system: str, message: str, length: int = 1) -> float:
        body = {
            "model": "model", "temperature": 0, "max_tokens": length, "ignore_eos": True,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": message}],
        }
        if setting != "nobody":
            body["cache_salt"] = user
        start = time.perf_counter()
        status, answer = web.post("/v1/chat/completions", body)
        assert status == 200, answer
        return time.perf_counter() - start

    def trial(question: str, side: bool) -> float:
        # Ben uses a new ID each time, so nothing that he sent before helps him.
        ben, text = f"ben-{next(names)}", some()
        other, short = some(), some(10)
        if question == "public":
            # The other text has the same pairs in another order, so it has as many tokens. Otherwise its length tells Ben the answer.
            return ask(ben, public if side else text_of(pick.sample(public_pairs, len(public_pairs))), short)
        if question == "private":
            ask("ana", public, text if side else other)
            return ask(ben, public, text)
        if question == "busy" and not side:
            return ask(ben, public, text)
        with ThreadPoolExecutor(1) as pool:
            running = pool.submit(ask, "ana", public, text if side and question == "together" else other, 40 if question == "busy" else 1)
            # Ana's request has to be there first. After this time it reads its prompt, or it writes already.
            time.sleep(0.02)
            seconds = ask(ben, public, text)
            running.result()
        return seconds

    results = {}
    try:
        web.wait_for(lambda: web.healthy() or process.poll() is not None, 600, "vLLM did not start")
        assert process.poll() is None, log.read_text(errors="replace")[-3000:]
        ask("ana", public, some())
        for question in questions:
            for side in (True, False) * 4:
                trial(question, side)
            sides = [side for side in (True, False) for _ in range(count // 2)]
            pick.shuffle(sides)
            trials = [(side, trial(question, side)) for side in sides]
            right, tried = results[question] = guesses(trials)
            low, high = span(right, tried)
            yes, no = (statistics.median(seconds for side, seconds in trials if side is world) * 1000 for world in (True, False))
            print(f"timing: {setting}, {question}: Ben guessed {right} of {tried} right, {right / tried:.0%} ({low:.0%} to {high:.0%}). "
                  f"Median {yes:.1f} ms if it is true, and {no:.1f} ms if not", flush=True)
    finally:
        web.stop(process)
    return results


def main() -> None:
    setting, count = sys.argv[2], int(sys.argv[3])
    # At its time limit, `timeout` sends this signal. Without an answer to it, the server would run on.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("timing: stopped at the time limit"))
    words = int(sys.argv[4]) if sys.argv[4:] else 200
    with tempfile.TemporaryDirectory() as folder:
        if setting != "check":
            measure(folder, setting, count, words, sys.argv[5:] or QUESTIONS)
            return
        for setting in ("leak", "notattle"):
            for question, (right, tried) in measure(folder, setting, count, words, ("private", "together")).items():
                share = right / tried
                if setting == "leak":
                    assert share > 0.9, f"the test does not notice a leak: {question}"
                else:
                    # By luck alone, he is right 24 of 30 times in fewer than 1 of 1,000 tests.
                    assert share < 0.8, f"Ben learns something about Ana's text: {question}"
    print("timing: all tests passed. This is a short test. docs/results.md has the results of the long one")


if __name__ == "__main__":
    if "NOTATTLE_LEAK" in os.environ:
        from vllm.entrypoints.cli.main import main as serve

        sys.argv[0] = "vllm"
        serve()
    else:
        main()
