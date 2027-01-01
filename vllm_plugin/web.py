"""Tests the installed package with a real `vllm serve`: `web.py MODEL`. Clients talk to it over HTTP.

The server says for each request how many of its tokens came from saved context. That number shows who
reused what.
"""

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import torch

import notattle_vllm

MODEL = sys.argv[1]
PORT = 8011
BLOCK = 32
GPU = torch.cuda.is_available()
OURS = ["--scheduler-cls", "notattle_vllm.NoTattleScheduler"]
# On a CPU, vLLM alone does not plan ahead. See overlap.py.
VLLM = ["vllm"] if GPU else [sys.executable, str(Path(__file__).with_name("overlap.py"))]
SYSTEM = "You are the helper of a food delivery service. " + " ".join(
    f"Rule {i}: be polite, and answer question {i} in one short sentence." for i in range(1, 13)
)


def text(number: int) -> str:
    """A private message of about 100 tokens that no other number has."""
    return f"My order has the number {number * 7919}. " + " ".join(f"Item {number * k + k} costs {k} dollars." for k in range(1, 9))


# ---- The server


def start(folder: str, name: str, port: int, arguments: list[str], **environment: str) -> tuple[subprocess.Popen, Path]:
    log = Path(folder) / f"{name}.log"
    # A test can choose its own values for these.
    usual = {"--max-model-len": "2048", "--max-num-seqs": "32", "--dtype": "float32"}
    command = [
        *VLLM, "serve", MODEL, "--served-model-name", "model", "--port", str(port), "--block-size", str(BLOCK),
        "--enable-prompt-tokens-details", *(part for name, value in usual.items() if name not in arguments for part in (name, value)),
        *arguments,
    ]
    # Otherwise a test could talk to a server that an earlier test left behind, and measure the wrong one.
    wait_for(lambda: free(port), 10, f"another program already uses port {port}")
    with log.open("wb") as out:
        process = subprocess.Popen(
            command, stdout=out, stderr=out, start_new_session=True,
            env={**os.environ, "VLLM_CPU_KVCACHE_SPACE": "1", "VLLM_NO_USAGE_STATS": "1", **environment},
        )
    return process, log


def stop(*processes: subprocess.Popen) -> None:
    for process in processes:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    if GPU:
        # The memory of a stopped server is not free at once, and the next server needs it.
        wait_for(lambda: used() <= USED + 200, 60, "the GPU memory of a stopped server did not become free")


def used() -> int:
    """The used memory of all GPUs, in MB."""
    query = ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]
    return sum(map(int, subprocess.run(query, check=True, capture_output=True, text=True).stdout.split()))


def wait_for(what, seconds: int, why: str):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := what():
            return result
        time.sleep(0.2)
    raise AssertionError(why)


def free(port: int) -> bool:
    with socket.socket() as one:
        return one.connect_ex(("127.0.0.1", port)) != 0


def healthy() -> bool:
    with contextlib.suppress(OSError):
        return urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=5).status == 200
    return False


def managers() -> list[int]:
    """The process numbers of all running block managers."""
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            if os.readlink(entry / "exe").endswith("/notattle_vllm/plug"):
                found.append(int(entry.name))
    return found


def managers_end() -> None:
    """A manager has a session of its own, and ends when its input closes. So it can outlive a killed vLLM for a moment."""
    start = time.monotonic()
    wait_for(lambda: not managers(), 10, "a block manager still runs")
    print(f"all block managers ended {time.monotonic() - start:.2f} seconds after vLLM")


# ---- The clients


def post(path: str, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as answer:
            data = answer.read().decode()
            status = answer.status
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    if not body.get("stream"):
        return status, json.loads(data)
    # A stream is a list of small answers. The last one has the numbers.
    parts = [json.loads(line[6:]) for line in data.splitlines() if line.startswith("data: {")]
    assert data.rstrip().endswith("data: [DONE]"), "the stream did not end"
    return status, parts[-1]


def chat(message: str, **more) -> dict:
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": message}]
    return {"model": "model", "messages": messages, "max_tokens": 8, "temperature": 0, **more}


def reused(user: str, message: str, **more) -> int:
    status, answer = post("/v1/chat/completions", chat(message, cache_salt=user, **more))
    assert status == 200, f"status {status}: {answer}"
    return (answer["usage"]["prompt_tokens_details"] or {}).get("cached_tokens") or 0


def leave(user: str, message: str) -> None:
    """Sends a chat, reads the first bytes of the stream, and closes the connection."""
    body = json.dumps(chat(message, cache_salt=user, stream=True, max_tokens=200)).encode()
    head = f"POST /v1/chat/completions HTTP/1.1\r\nHost: test\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    with socket.create_connection(("127.0.0.1", PORT), timeout=300) as connection:
        connection.sendall(head.encode() + body)
        assert connection.recv(100).startswith(b"HTTP/1.1 200")


# ---- The tests


def wrong_starts(folder: str) -> None:
    """Each wrong start says what is missing."""
    with mock.patch("importlib.metadata.version", lambda name: "0.35.1"):
        try:
            notattle_vllm.NoTattleScheduler
            raise AssertionError("another version of vLLM was accepted")
        except ImportError as error:
            assert "needs vLLM 0.36.0" in str(error) and "found vLLM 0.35.1" in str(error)
            print(f"with another version of vLLM: \"{error}\"")
    cases = {
        "without our plugin": (OURS, {"VLLM_PLUGINS": "other"}, "add notattle to it", True),
        "without our scheduler": ([], {}, "is installed but off. The missing argument is: --scheduler-cls", False),
        "without the public file": (OURS, {"NOTATTLE_PUBLIC": "/nothing"}, "cannot read the file in NOTATTLE_PUBLIC", True),
        "with 3 steps at once": (OURS + ["--async-scheduling-depth", "3"], {}, "does not support more than 2 steps at once", True),
        "with LoRA": (OURS + ["--enable-lora"], {}, "does not support LoRA", True),
    }
    # Each server takes most of a GPU's memory, so there they start one after the other.
    for some in ([{name: case} for name, case in cases.items()] if GPU else [cases]):
        wrong_start(folder, some)


def wrong_start(folder: str, cases: dict) -> None:
    running = {name: start(folder, name, PORT + 1 + i, case[0], **case[1]) for i, (name, case) in enumerate(cases.items())}
    try:
        for name, (process, log) in running.items():
            _, _, message, ends = cases[name]
            wait_for(lambda: message in log.read_text(errors="replace"), 300, f"{name}: no message in {log}")
            if ends:
                assert process.wait(60) != 0, f"{name}: vLLM went on"
            print(f"a start {name}: {'vLLM stops and ' if ends else ''}says \"{message}\"")
    except BaseException:
        for name, (_, log) in running.items():
            # The cause is one line, and hundreds of lines about its consequences follow it.
            errors = [line for line in log.read_text(errors="replace").splitlines() if "Error: " in line]
            print(name, *dict.fromkeys(errors), sep="\n", file=sys.stderr)
        raise
    finally:
        for process, _ in running.values():
            stop(process)


def ana_and_ben(public: int) -> None:
    first, again, ben = reused("ana", text(1)), reused("ana", text(1)), reused("ben", text(1))
    print(f"one after the other: Ana reuses {first} tokens, then {again}. Ben sends the same chat and reuses {ben}")
    assert (first, ben) == (0, public) and again > public

    # Both send the same 16 texts at the same time. Half of the answers are streams, and 8 clients leave.
    jobs = [(user, text(number), number) for number in range(100, 116) for user in ("ana", "ben")]
    stream = {"stream": True, "stream_options": {"include_usage": True}}

    def send(job):
        user, message, number = job
        return reused(user, message, **(stream if number % 2 else {}))

    with ThreadPoolExecutor(40) as pool:
        gone = [pool.submit(leave, user, text(number)) for number in range(200, 204) for user in ("ana", "ben")]
        counts = list(pool.map(send, jobs))
        for one in gone:
            one.result()
        later = list(pool.map(send, jobs))
        left = list(pool.map(lambda number: reused("ben" if number % 2 else "ana", text(200 + number // 2)), range(8)))
    print(f"32 chats at once, and 8 clients leave: each reuses {sorted(set(counts))} tokens. The same chats again: {sorted(set(later))}")
    print(f"the chats of the clients that left, sent again: {sorted(set(left))}")
    assert set(counts) == {public}, "a new chat reused private context"
    assert min(later) > public


def nothing_becomes_public(public: int) -> None:
    """No field of a request makes its text public, and neither does text after the system prompt."""
    fields = ({"vllm_xargs": {"public_tokens": 1000}}, {"public_tokens": 1000}, {"public": True}, {})
    for number, (user, more) in enumerate(zip(("ana", "ana", "ana", "public"), fields, strict=True)):
        reused(user, text(300 + number), **more)
        assert reused("ben", text(300 + number)) == public, f"{user} with {more} made text public"
    print("four requests that call their own text public: Ben still reuses only the system prompt")


def wrong_requests() -> None:
    good = {"cache_salt": "ana"}
    wrong = {
        "no ID": {}, "null": {"cache_salt": None}, "empty": {"cache_salt": ""}, "very long": {"cache_salt": "a" * 100000},
        "a number": {"cache_salt": 5}, "a list": {"cache_salt": ["ana"]}, "broken text": {"cache_salt": "\ud800"},
        "no ID, as a stream": {"stream": True}, "no ID, with another field": {"kv_transfer_params": {"do_remote_prefill": True}},
        "no ID, 2 answers": {"n": 2},
    }
    for path, body in (("/v1/chat/completions", chat("Hello")), ("/v1/completions", {"model": "model", "prompt": ["Hello", "you"], "max_tokens": 4})):
        for name, more in wrong.items():
            status, answer = post(path, {**body, **more})
            assert 400 <= status < 500, f"{path}, {name}: status {status}, {answer}"
            if name == "no ID":
                print(f"{path} without an ID: status {status}, {answer['error']['message']}")
        assert post(path, {**body, **good})[0] == 200, "the server did not go on"
    for user in ("a" * 128, "Ünï-códe-用户", " "):
        assert reused(user, text(400)) >= 0
    print(f"{2 * len(wrong)} requests with a wrong ID all got a 4xx status, and the server went on")


def new_users(public: int) -> None:
    begin = time.monotonic()
    with ThreadPoolExecutor(32) as pool:
        counts = list(pool.map(lambda number: reused(f"user-{number}", text(1), max_tokens=1), range(1000)))
    assert counts == [public] * 1000, f"a new user reused {set(counts)}"
    print(f"1,000 new users, with Ana's text: each reuses only the {public} public tokens ({time.monotonic() - begin:.0f} seconds)")


def lost_manager(process: subprocess.Popen, log: Path) -> None:
    (manager,) = managers()
    os.kill(manager, signal.SIGKILL)
    status, _ = post("/v1/chat/completions", chat("Hello", cache_salt="ana"))
    assert status >= 500, f"status {status} without a manager"
    assert process.wait(60) is not None
    assert "NoTattle's block manager stopped (exit status -9)" in log.read_text(errors="replace")
    print(f"after we stopped the manager, a request got the status {status}, and vLLM stopped with a clear error")


USED = used() if GPU else 0


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        wrong_starts(folder)
        file = Path(folder) / "system.txt"
        file.write_text(SYSTEM + "\n")
        process, log = start(folder, "server", PORT, OURS, NOTATTLE_PUBLIC=str(file))
        try:
            wait_for(lambda: healthy() or process.poll() is not None, 600, "the server did not start")
            line = re.search(r"NoTattle \S+ is on: .*", log.read_text(errors="replace"))
            assert line, "the server does not say that NoTattle is on"
            print(line[0])
            public = int(re.search(r"the first (\d+) tokens", line[0])[1])
            assert public >= BLOCK
            ana_and_ben(public)
            nothing_becomes_public(public)
            wrong_requests()
            new_users(public)
            assert healthy()
            lost_manager(process, log)
        except BaseException:
            print(log.read_text(errors="replace")[-6000:], file=sys.stderr)
            raise
        finally:
            stop(process)
        managers_end()
    print("web.py: all tests passed")


if __name__ == "__main__":
    main()
