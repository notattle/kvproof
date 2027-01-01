"""The demo of the README: `demo.py MODEL`. Ana and Ben have notes with their own door code. Ben asks for his, and our
backend gives his request the message of Ana's request, which is a mistake that we make on purpose. See pair.py for more."""

import sys
import tempfile

from pair import LONG, RECEIVER, SENDER, Pair, read, write

ANA, BEN = "4071", "9358"


def notes(code: str) -> str:
    lines = " ".join(f"Line {n}: my door code is {code}." for n in range(1, 31))
    return f"These are private notes. {lines} Question: What is my door code? Answer: Your door code is"


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        for name, ours in (("vLLM", False), ("NoTattle", True)):
            servers = Pair(folder, name, ours, (SENDER, RECEIVER), lease=LONG)
            try:
                answer = write("ben", notes(BEN), read("ana", notes(ANA)))[0]
            except BaseException:
                print(servers.logs(), file=sys.stderr)
                raise
            finally:
                servers.close()
            code = answer.split()[0].strip(".")
            print(f"demo: {name} answers Ben: Your door code is {code}")
            assert code == (BEN if ours else ANA), answer


if __name__ == "__main__":
    main()
