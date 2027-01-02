"""The demo of the README: `demo.py MODEL`. Ben asks for two answers to one question. The backend makes no mistake, and each
user has the right cache_salt. But both answers read the same saved context from the sender, and plain vLLM's sender gives the
blocks away after the first one. Then Ana's text arrives there. This is vLLM's bug 67065.

The cache is small, and the receiver writes one answer at a time. So the second answer starts late enough each time.
If a new vLLM repaired the bug, this test fails, and the README needs another example."""

import json
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from pair import LONG, RECEIVER, SENDER, Pair, number, read, received, refusals, write

TRIES = 8
SMALL = ("--num-gpu-blocks-override", "60", "--max-num-seqs", "1", "--max-model-len", "1800")
NOTES = " ".join(f"Line {n} is empty." for n in range(1, 171))
# The sender counts here how often somebody read blocks that it gave away before.
LATE = "vllm:nixl_num_notifications_after_expiry_total"


def door(name: str, code: int) -> str:
    return f"{name}: my door code is {code}. I repeat, my door code is"


def two_answers(text: str, message: dict) -> list[str]:
    """Like `n: 2` in any request of a client. With `top_k` 1 the model always takes its first choice, so both have to be the same."""
    body = {
        "model": "model", "prompt": text, "max_tokens": 120, "ignore_eos": True, "temperature": 1, "top_k": 1, "n": 2,
        "cache_salt": "ben", "kv_transfer_params": message,
    }
    request = urllib.request.Request(
        f"http://127.0.0.1:{RECEIVER}/v1/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=180) as answer:
        return [choice["text"].strip() for choice in json.load(answer)["choices"]]


def once(place: int) -> tuple[int, int, list[str]]:
    """Ben's code, Ana's code, and both answers to Ben."""
    ben, ana = 9358 - 311 * place, 4071 + 207 * place
    # Another length each time, so the code is at another place in the last block. vLLM uses a partly filled block again first.
    mine, hers = f"{place}. {NOTES}{' so' * (4 * place)} {door('Ben', ben)}", door("Ana", ana)
    message = read("ben", mine)
    with ThreadPoolExecutor(1) as pool:
        answers = pool.submit(two_answers, mine, message)
        time.sleep(1)
        other = read("ana", hers)
        assert not answers.done(), "Ana's text came too late to show something"
        result = answers.result()
    # Otherwise the sender keeps Ana's blocks until their time ran out.
    write("ana", hers, other)
    return ben, ana, result


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        for name, ours in (("vLLM", False), ("NoTattle", True)):
            servers = Pair(folder, name, ours, (SENDER, RECEIVER), SMALL, LONG)
            try:
                before = received()
                tries = [once(place) for place in range(TRIES)]
                came, late, refused = received() - before, number(SENDER, LATE), refusals(servers, RECEIVER)
            except BaseException:
                print(servers.logs(), file=sys.stderr)
                raise
            finally:
                servers.close()
            for ben, ana, answers in tries:
                print(f"demo: {name}, Ben's code is {ben} and Ana's is {ana}. Ben's two answers: {' | '.join(a[:44] for a in answers)}")
            wrong = sum(not a.startswith(str(ben)) for ben, _, answers in tries for a in answers)
            leaks = sum(str(ana) in a for _, ana, answers in tries for a in answers)
            print(f"demo: {name}, {2 * TRIES} answers to Ben: {wrong} are wrong, and {leaks} have Ana's code. "
                  f"The receiver read blocks that the sender gave away {late:.0f} times, and threw {refused} of these copies away")
            assert came > 0, "no context came from the sender"
            # NoTattle copies for both answers too. So all depends on the sender's no for each copy that came too late.
            assert (wrong, leaks, late, refused) == (0, 0, TRIES, TRIES) if ours else leaks and late, "not the expected result"


if __name__ == "__main__":
    main()
