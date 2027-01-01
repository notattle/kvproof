"""Tests two real `vllm serve` that share the work: `pair.py MODEL`. One reads the prompt, and the other gets the
saved context over NIXL and writes the answer. This file is also the backend: it carries the message between them.

It runs plain vLLM first, and then both servers with NoTattle.
"""

import contextlib
import json
import os
import re
import signal
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import web
from web import BLOCK, GPU, OURS, managers, managers_end, stop, wait_for

HERE = Path(__file__).parent
web.VLLM = [sys.executable, str(HERE / "faults.py")]
SENDER, RECEIVER, STRICT = 8021, 8022, 8023
# The sender keeps its blocks this long, or longer if the receiver gives signs of life.
LEASE = 20
LONG = 200
# So few blocks in each server that old ones soon go to a new use.
CACHE = 200
ASK = {"do_remote_decode": True, "do_remote_prefill": False}


def prompt(word: str, number: int) -> str:
    """A private text of a few hundred tokens."""
    items = " ".join(f"{word} item {number * k + k} costs {k} dollars." for k in range(1, 26))
    return f"Order {number * 7919}. {items} The secret word is {word}. The secret word is"


# ---- The servers


class Pair:
    """A sender and its receivers. RECEIVER reads the prompt again after a failed transfer, and STRICT gives an error."""

    def __init__(
        self, folder: str, name: str, ours: bool, ports: tuple[int, ...] = (SENDER, RECEIVER, STRICT),
        more: tuple[str, ...] = ("--num-gpu-blocks-override", str(CACHE)), lease: int = LEASE, buffer: str = "cuda" if GPU else "cpu",
    ):
        self.folder, self.name, self.ours, self.more, self.lease, self.servers = folder, name, ours, more, lease, {}
        self.buffer = buffer
        self.faults = Path(folder) / f"{name}-faults.json"
        self.order()
        for port in ports:
            self.start(port)
        for port in ports:
            self.ready(port)

    def order(self, **faults) -> None:
        new = self.faults.with_suffix(".new")
        new.write_text(json.dumps(faults))
        new.rename(self.faults)

    def start(self, port: int) -> None:
        assert not healthy(port), f"an old server still runs on {port}"
        place = port - SENDER
        config = {
            "kv_connector": "NixlConnector", "kv_role": "kv_consumer" if place else "kv_producer",
            "kv_load_failure_policy": "fail" if port == STRICT else "recompute", "kv_buffer_device": self.buffer,
            "kv_connector_extra_config": {"kv_lease_duration": self.lease},
        }
        arguments = [*self.more, "--kv-transfer-config", json.dumps(config), *(OURS if self.ours else [])]
        more = {"NOTATTLE_FAULTS": str(self.faults), "VLLM_NIXL_SIDE_CHANNEL_PORT": str(5600 + place)}
        if GPU:
            more["CUDA_VISIBLE_DEVICES"] = str(min(place, 1))
            if "--gpu-memory-utilization" not in arguments:
                arguments += ["--gpu-memory-utilization", "0.4"]
        else:
            more["VLLM_CPU_OMP_THREADS_BIND"] = str(place)
        self.servers[port] = web.start(self.folder, f"{self.name}-{port}", port, arguments, **more)

    def ready(self, port: int) -> None:
        process, log = self.servers[port]
        wait_for(lambda: healthy(port) or process.poll() is not None, 600, f"the server on {port} did not start")
        assert process.poll() is None, log.read_text(errors="replace")[-6000:]
        assert not self.ours or re.search(r"NoTattle \S+ is on", log.read_text(errors="replace"))

    def kill(self, port: int) -> None:
        process, _ = self.servers.pop(port)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()

    def logs(self) -> str:
        return "\n".join(f"--- {port}\n{log.read_text(errors='replace')[-5000:]}" for port, (_, log) in self.servers.items())

    def close(self) -> None:
        # All at once, because `stop` waits until the memory of all GPUs is free.
        stop(*(process for process, _ in self.servers.values()))


def healthy(port: int) -> bool:
    with contextlib.suppress(OSError):
        return urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5).status == 200
    return False


def number(port: int, name: str) -> float:
    """One of the numbers that a vLLM server gives about itself."""
    data = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=30).read().decode()
    return sum(float(value) for value in re.findall(rf"^{re.escape(name)}(?:{{[^}}]*}})? (\S+)$", data, re.M))


def received(port: int = RECEIVER) -> int:
    """How many tokens came from a sender so far."""
    return int(number(port, "vllm:external_prefix_cache_hits_total"))


# ---- The backend


def ask(port: int, user: str, text: str, tokens: int, message: dict | None = None) -> tuple[int, dict]:
    body = {"model": "model", "prompt": text, "max_tokens": tokens, "temperature": 0, "cache_salt": user}
    if message is not None:
        body["kv_transfer_params"] = message
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def read(user: str, text: str) -> dict:
    """The sender reads the prompt. It returns the message for the receiver."""
    status, answer = ask(SENDER, user, text, 1, ASK)
    assert status == 200 and answer["kv_transfer_params"]["remote_block_ids"], answer
    return answer["kv_transfer_params"]


def write(user: str, text: str, message: dict | None, port: int = RECEIVER) -> tuple[str, int]:
    """The receiver writes the answer. It returns the text, and how many tokens it had saved itself."""
    status, answer = ask(port, user, text, 16, message)
    assert status == 200, f"status {status}: {answer}"
    details = answer["usage"].get("prompt_tokens_details") or {}
    return answer["choices"][0]["text"], details.get("cached_tokens") or 0


def leave(user: str, text: str, message: dict, seconds: float) -> None:
    """Sends a request to the receiver, and closes the connection after some time."""
    body = json.dumps({
        "model": "model", "prompt": text, "max_tokens": 200, "temperature": 0, "cache_salt": user, "stream": True,
        "kv_transfer_params": message,
    }).encode()
    head = f"POST /v1/completions HTTP/1.1\r\nHost: test\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    with socket.create_connection(("127.0.0.1", RECEIVER), timeout=120) as connection:
        connection.sendall(head.encode() + body)
        time.sleep(seconds)


def all_free(port: int, seconds: int = 3 * LEASE) -> None:
    """Each block of this server becomes free again."""
    wait_for(lambda: number(port, "vllm:kv_cache_usage_perc") == 0, seconds, f"blocks of the server on {port} stay reserved")


# ---- The tests


def together() -> dict[str, str]:
    """Ana and Ben at once, with 8 texts that both send and 8 that only one of them sends."""
    jobs = [(user, prompt("apple", 100 + n)) for n in range(8) for user in ("ana", "ben")]
    jobs += [("ana" if n % 2 else "ben", prompt("cherry" if n % 2 else "bread", 200 + n)) for n in range(8)]
    with ThreadPoolExecutor(24) as pool:
        texts = list(pool.map(lambda job: write(*job, read(*job))[0], jobs))
    return {f"{user}: {text}": answer for (user, text), answer in zip(jobs, texts, strict=True)}


def swapped(own: bool) -> None:
    """Ben's request comes with the message for Ana's."""
    ana, ben = prompt("apple", 301), prompt("bread", 302)
    right = write("alone-1", ben, None)[0]
    before = received()
    message = read("ana", ana)
    text = write("ben", ben, message)[0]
    later = write("ben", ben, None)[0]
    if own:
        print(f"plain vLLM, Ben's request with the message for Ana's: {'another' if text != right else 'the right'} answer, "
              f"{'with' if 'apple' in text else 'without'} words of Ana. Ben's next request, without a message: "
              f"{'another' if later != right else 'the right'} answer")
        assert text != right, "the test does not notice context of another user"
        return
    assert (text, later) == (right, right) and received() == before, "Ben's request used Ana's context"
    # The same text does not help either, because the user is another one.
    message_2 = read("ana", ben)
    assert write("carl", ben, message_2)[0] == right and received() == before, "Carl's request used Ana's context"
    # Another text of the same user, also if one text is the start of the other.
    long = ben + " bread. " + prompt("bread", 303)
    for text, other in ((ben, long), (long, ben)):
        message_3, alone = read("dora", other), write("alone-2", text, None)[0]
        assert write("dora", text, message_3)[0] == alone and received() == before, "a request used context of another text"
    # The wrong requests did not use up the messages.
    assert write("ana", ana, message)[0] == write("alone-3", ana, None)[0] and received() > before
    print("NoTattle, messages swapped between users and between texts: 4 of 4 requests read their prompt again and gave the right "
          "answer. Then the right request still used its message")


def twice(pair: Pair, own: bool) -> None:
    """A backend sends the same message two times. In between, both servers give the blocks to Ben."""
    text = prompt("apple", 311)
    right = write("alone-0", text, None)[0]
    start = time.monotonic()
    message = read("ana", text)
    assert write("ana", text, message)[0] == right
    # vLLM itself refuses a message that is older than the lease. So plain vLLM gets a long lease for this test.
    before = refusals(pair, RECEIVER)
    jobs = [(port, prompt("bread", 800 + n) + prompt("bread", 900 + n)) for n in range(CACHE // 12) for port in (SENDER, RECEIVER)]
    with ThreadPoolExecutor(16) as pool:
        answers = list(pool.map(lambda job: ask(job[0], "ben", job[1], 1), jobs))
    assert all(status == 200 for status, _ in answers), answers
    seconds = time.monotonic() - start
    if not own:
        # Only the sender's answer counts here, and not the receiver's clock.
        pair.order(**{"no clock": True})
    second = write("ana", text, message)[0]
    if own:
        print(f"plain vLLM, a message that comes a second time after {seconds:.0f} of {LONG} seconds, when the sender gave the blocks to Ben: "
              f"{'another' if second != right else 'the right'} answer, {'with' if 'bread' in second else 'without'} words of Ben")
        assert seconds < LONG, f"the second use came too late to show something, after {seconds:.0f} seconds"
    else:
        pair.order()
        assert second == right and refusals(pair, RECEIVER) == before + 1, "a message was used two times"
        print("NoTattle, a message that comes a second time: the sender says no, and the receiver gives the right answer")


NO = "did not confirm"


def refusals(pair: Pair, port: int) -> int:
    """How often the sender did not confirm a copy for this receiver."""
    return pair.servers[port][1].read_text(errors="replace").count(NO)


def too_late(folder: str, ours: bool) -> None:
    """The sender's time runs out while the receiver copies, and Ben gets the blocks. The receiver's clock does not help."""
    pair = Pair(folder, "late-ours" if ours else "late-own", ours, (SENDER, RECEIVER), lease=5)
    try:
        text = prompt("apple", 321)
        right = write("alone-10", text, None)[0]
        message = read("ana", text)
        pair.order(**{"hold": True, "no clock": True})
        with ThreadPoolExecutor(1) as one, ThreadPoolExecutor(8) as many:
            answer = one.submit(write, "ana", text, message)
            try:
                time.sleep(13)
                jobs = [prompt("bread", 800 + n) + prompt("bread", 900 + n) for n in range(CACHE // 12)]
                assert all(status == 200 for status, _ in many.map(lambda job: ask(SENDER, "ben", job, 1), jobs))
                assert not answer.done(), "the receiver did not wait"
            finally:
                pair.order(**{"no clock": True})
            got = answer.result()[0]
        pair.order()
        if not ours:
            print(f"plain vLLM, the sender gave the blocks to Ben before the copy: {'another' if got != right else 'the right'} answer, "
                  f"{'with' if 'bread' in got else 'without'} words of Ben")
            assert got != right, "the test does not notice blocks that came too late"
            return
        assert got == right and refusals(pair, RECEIVER) == 1, "the receiver used blocks that the sender did not hold any more"
        assert write("ana", text, None)[0] == right
        all_free(SENDER)
        all_free(RECEIVER)
        print("NoTattle, the sender gave the blocks to Ben before the copy: the sender said no, and the receiver gave the right answer")
    except BaseException:
        print(pair.logs(), file=sys.stderr)
        raise
    finally:
        pair.close()


def two_receivers(pair: Pair) -> None:
    """A backend sends one message to two receivers at once."""
    texts = [prompt("apple", 330 + n) for n in range(12)]
    right = [write(f"alone-{n}", text, None)[0] for n, text in enumerate(texts)]
    before = sum(refusals(pair, port) for port in (RECEIVER, STRICT))
    for text, answer in zip(texts, right, strict=True):
        message = read("ana", text)
        with ThreadPoolExecutor(2) as pool:
            both = [pool.submit(write, "ana", text, message, port) for port in (RECEIVER, STRICT)]
            assert [one.result()[0] for one in both] == [answer, answer]
    count = sum(refusals(pair, port) for port in (RECEIVER, STRICT)) - before
    # Each message gets one yes, and no request failed. So the other receiver heard a no.
    assert count == len(texts), f"{count} refusals for {len(texts)} messages"
    all_free(SENDER)
    print(f"NoTattle, {len(texts)} messages that each went to two receivers at once: {count} times one of them got a no and read the "
          "prompt itself. All answers were right")


def cancels(pair: Pair) -> None:
    for name, slow, seconds in (("before", 0, 0.0), ("during", 4, 1.5), ("after", 0, 1.5)):
        texts = [prompt("apple", 400 + 10 * int(slow) + int(10 * seconds) + 100 * n) for n in range(4)]
        messages = [read("ana", text) for text in texts]
        pair.order(slow=slow)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda job: leave("ana", *job, seconds), zip(texts, messages, strict=True)))
        for port in (SENDER, RECEIVER):
            all_free(port)
        pair.order()
        for text in texts:
            answer, saved = write("ana", text, None)
            assert name == "after" or saved == 0, f"after a cancel {name} the transfer, a request found {saved} tokens"
            assert answer == write("alone-4", text, None)[0]
            assert write("ben", text, None)[1] == 0
    print("4 cancels each before, during and after a transfer: all blocks became free again, nobody found a block of a cancelled "
          "transfer, and later answers were right")


def failures(pair: Pair) -> None:
    for name, faults in (("a failed transfer", {"fail": True}), ("a transfer that takes too long", {"slow": LEASE + 4, "mute": True})):
        text = prompt("apple", 501 + len(faults))
        right = write("alone-5", text, None)[0]
        messages = [read("ana", text), read("ben", text)]
        pair.order(**faults)
        with ThreadPoolExecutor(2) as pool:
            again = pool.submit(write, "ana", text, messages[0])
            strict = pool.submit(ask, STRICT, "ben", text, 16, messages[1])
            assert again.result() == (right, 0), "after a failed transfer the answer was wrong"
            status = strict.result()[0]
        pair.order()
        assert status == 500, f"status {status} after {name}"
        assert ask(STRICT, "ben", text, 16)[1]["usage"]["prompt_tokens_details"] in (None, {"cached_tokens": 0}) or \
            write("ben", text, None, STRICT)[0] == right
        all_free(SENDER)
        print(f"{name}: with \"recompute\" the receiver reads the prompt and gives the right answer, and with \"fail\" the status is {status}")


def wrong_messages(pair: Pair) -> None:
    text = prompt("apple", 601)
    good = read("ana", text)
    wrong = {
        "no user": {"notattle_user": None}, "tokens as text": {"notattle_tokens": "abc"}, "one token less": {"notattle_tokens": good["notattle_tokens"][1:]},
        "a token below 0": {"notattle_tokens": [-1] * len(good["notattle_tokens"])}, "no blocks": {"remote_block_ids": []},
        "blocks as text": {"remote_block_ids": [["a"]]}, "no sender": {"remote_engine_id": None}, "no port": {"remote_port": None},
        "no time": {"remote_blocks_expiry_time": None}, "the wrong way": {"do_remote_decode": True},
        "no name of the sender's manager": {"notattle_sender": None}, "no number": {"notattle_number": None},
        "no number of public blocks": {"notattle_public": None}, "no block size": {"notattle_block_size": None}, "the number 0": {"notattle_number": 0}, "a number as text": {"notattle_number": "1"}, "a number that is too large": {"notattle_number": 2**64},
    }
    for name, change in wrong.items():
        status, answer = ask(RECEIVER, "ana", text, 4, {**good, **change})
        assert status == 400, f"{name}: status {status}, {answer}"
    for message, tokens in ((good, 1), (ASK, 5)):
        assert ask(SENDER, "ana", text, tokens, message)[0] == 400
    right = write("alone-6", text, None)[0]
    # No sender says yes for a transfer of another one.
    before = refusals(pair, RECEIVER)
    assert write("ana", text, {**read("ana", text), "notattle_sender": "a" * 65})[0] == right and refusals(pair, RECEIVER) == before + 1
    count = received()
    # A sender with blocks of another size means other blocks with the same numbers.
    assert write("ana", text, {**good, "notattle_block_size": 2 * BLOCK})[0] == right and received() == count
    assert write("ana", text, good)[0] == right and received() > count
    print(f"{len(wrong) + 2} wrong messages all got the status 400, and the servers went on")


def deaths(pair: Pair) -> None:
    text = prompt("apple", 701)
    right = write("alone-7", text, None)[0]
    # The receiver stops during a transfer.
    message = read("ana", text)
    pair.order(slow=60)
    with ThreadPoolExecutor(1) as pool:
        lost = pool.submit(leave, "ana", text, message, 3)
        time.sleep(1.5)
        pair.kill(RECEIVER)
        lost.result()
    pair.order()
    all_free(SENDER)
    pair.start(RECEIVER)
    pair.ready(RECEIVER)
    count = received()
    assert write("ana", text, read("ana", text))[0] == right and received() > count
    print("the receiver died during a transfer: the sender's blocks became free again, and a new receiver works")
    # The sender stops before one transfer, and during another one.
    first, second = read("ana", prompt("apple", 702)), read("ana", prompt("apple", 703))
    pair.order(slow=3)
    with ThreadPoolExecutor(1) as pool:
        during = pool.submit(write, "ana", prompt("apple", 702), first)
        time.sleep(1)
        pair.kill(SENDER)
        middle = during.result()[0]
    pair.order()
    late = write("ana", prompt("apple", 703), second)[0]
    assert (middle, late) == (write("alone-8", prompt("apple", 702), None)[0], write("alone-9", prompt("apple", 703), None)[0])
    all_free(RECEIVER)
    print("the sender died before and during a transfer: the receiver gave the right answers and went on")
    # The manager of a new sender counts from 1 again, like the one before it.
    pair.start(SENDER)
    pair.ready(SENDER)
    count = received()
    texts = [prompt("apple", 710 + n) for n in range(8)]
    assert all(write("ana", text, read("ana", text))[0] == write(f"alone-{text[:20]}", text, None)[0] for text in texts)
    assert received() - count > 8 * BLOCK, "the receiver refuses the messages of the new sender"
    print("a new sender in its place: the receiver uses its messages")


def through_normal_memory(folder: str) -> None:
    """On a GPU, vLLM can send blocks through normal memory. It is wrong there if it reads a prompt in parts, so NoTattle refuses it."""
    parts = ("--num-gpu-blocks-override", str(CACHE), "--max-num-batched-tokens")
    for buffer, part in (("cuda", 100), ("cpu", 96), ("cpu", 100)):
        # With blocks of 32 tokens, a part of 96 ends with a block, and a part of 100 in the middle of one.
        plain = Pair(folder, f"own-{buffer}-{part}", False, (SENDER, RECEIVER), (*parts, str(part)), LONG, buffer)
        try:
            for n in range(12):
                write("ana", prompt("apple", 1000 + n), read("ana", prompt("apple", 1000 + n)))
            texts = [prompt("bread", 1100 + n) for n in range(12)]
            answers = [write("ben", text, read("ben", text))[0] for text in texts]
            right = [write(f"alone-{n}", text, None)[0] for n, text in enumerate(texts)]
        finally:
            plain.close()
        wrong = sum(a != b for a, b in zip(answers, right, strict=True))
        print(f"plain vLLM, prompts read in parts of {part} tokens, sent {'through normal memory' if buffer == 'cpu' else 'from GPU to GPU'}: "
              f"{wrong} of {len(texts)} of Ben's answers are wrong, and {sum('apple' in a for a in answers)} have words of Ana")
        assert bool(wrong) == ((buffer, part) == ("cpu", 100))
    ours = Pair(folder, "refused", True, (), buffer="cpu")
    ours.start(RECEIVER)
    process, log = ours.servers[RECEIVER]
    try:
        assert process.wait(300) != 0 and "does not support transfers through normal memory" in log.read_text(errors="replace")
    finally:
        ours.close()
    print("NoTattle refuses transfers through normal memory on a GPU")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        plain = Pair(folder, "own", False, (SENDER, RECEIVER), lease=LONG)
        try:
            answers = together()
            swapped(True)
            twice(plain, True)
        except BaseException:
            print(plain.logs(), file=sys.stderr)
            raise
        finally:
            plain.close()
        pair = Pair(folder, "notattle", True)
        try:
            count = received()
            ours = together()
            assert received() > count, "no context came from the sender"
            same = sum(ours[name] == answer for name, answer in answers.items())
            print(f"Ana and Ben at once: {same} of {len(answers)} answers are the same as with plain vLLM. {received() - count} tokens came from the sender")
            assert same == len(answers)
            swapped(False)
            twice(pair, False)
            two_receivers(pair)
            wrong_messages(pair)
            cancels(pair)
            failures(pair)
            deaths(pair)
        except BaseException:
            print(pair.logs(), file=sys.stderr)
            raise
        finally:
            pair.close()
        too_late(folder, False)
        too_late(folder, True)
        if GPU:
            through_normal_memory(folder)
        managers_end()
    print(f"pair.py: all tests passed, with blocks of {BLOCK} tokens")


if __name__ == "__main__":
    main()
