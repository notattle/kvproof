"""Lets the tests disturb a transfer between two vLLM processes: import it before vLLM starts.

`faults.py serve MODEL ...` is `vllm serve MODEL ...`, and reads its orders from the JSON file in NOTATTLE_FAULTS:

- `slow`: the receiver notices the end of a transfer only after this many seconds.
- `fail`: each transfer counts as failed.
- `hold`: the receiver starts to read the sender's memory only after this order is gone.
- `no clock`: the receiver does not compare the clocks, so it never notices that the sender's time ran out.
- `mute`: the receiver sends no signs of life, so the sender does not keep the blocks longer.
"""

import json
import os
import sys
import time
from pathlib import Path

import overlap  # noqa: F401
from vllm.distributed.kv_transfer.kv_connector.v1.nixl.pull_worker import NixlPullConnectorWorker as Worker

_poll, _heartbeats = Worker._pop_done_transfers, Worker._send_heartbeats
_since: dict[str, float] = {}
# A test in the same process changes this directly.
orders: dict = {}


def _orders() -> dict:
    file = os.environ.get("NOTATTLE_FAULTS")
    return json.loads(Path(file).read_text()) if file else orders


def _slow_poll(self, transfers):
    now, wanted = time.monotonic(), _orders()
    ready = {name: handles for name, handles in transfers.items() if now - _since.setdefault(name, now) >= wanted.get("slow", 0)}
    done, failed = _poll(self, ready)
    transfers.update(ready)
    for name in done:
        del transfers[name], _since[name]
    return done, failed | done if wanted.get("fail") else failed


def _mute_heartbeats(self, metadata):
    if not _orders().get("mute"):
        _heartbeats(self, metadata)


def _held_read(self, name, meta):
    while _orders().get("hold"):
        time.sleep(0.1)
    _read(self, name, meta)


def _no_clock(self, meta):
    return not _orders().get("no clock") and _expired(self, meta)


_read, _expired = Worker._read_blocks_for_req, Worker._is_remote_read_expired
Worker._read_blocks_for_req, Worker._is_remote_read_expired = _held_read, _no_clock
Worker._pop_done_transfers, Worker._send_heartbeats = _slow_poll, _mute_heartbeats

if __name__ == "__main__":
    from vllm.entrypoints.cli.main import main

    sys.argv[0] = "vllm"
    main()
