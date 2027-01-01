"""After a copy, the receiver asks the sender whether it still held the blocks for this transfer.

The question goes over the connection on which vLLM asks the sender for its addresses. The sender's side of it is a
thread in the process of the manager, so it can answer while a step runs.
"""

import time

import msgspec
import zmq

from vllm.distributed.kv_transfer.kv_connector.v1.nixl.metadata import GET_META_MSG
from vllm.utils.network_utils import make_zmq_path, make_zmq_socket

ASK = "notattle_confirm"
# After this many seconds without an answer, the transfer failed.
PATIENCE = 5.0
# A sender answers in about a millisecond. So vLLM waits this long for it, and otherwise looks again after the next step.
SHORT = 0.02


class Questions:
    """The receiver's side. Nothing here waits longer than `SHORT`."""

    def __init__(self) -> None:
        self.context, self.poller = zmq.Context(), zmq.Poller()
        self.sockets: dict[tuple[str, int], zmq.Socket] = {}
        self.open: dict[int, tuple[str, float]] = {}
        self.next = 0

    def ask(self, request_id: str, host: str, port: int, name: str, number: int) -> None:
        if (host, port) not in self.sockets:
            socket = make_zmq_socket(self.context, make_zmq_path("tcp", host, port), zmq.DEALER, bind=False, linger=0)
            self.sockets[host, port] = socket
            self.poller.register(socket, zmq.POLLIN)
        self.next += 1
        self.open[self.next] = request_id, time.monotonic() + PATIENCE
        self.sockets[host, port].send_multipart((b"", msgspec.msgpack.encode((ASK, name, (self.next, number)))))

    def answers(self, wait: bool) -> dict[str, bool]:
        """The requests whose sender answered, or did not answer in time. Only a clear yes is one."""
        found, end = {}, time.monotonic() + (SHORT if wait else 0)
        while self.open:
            ready = self.poller.poll(max(0, end - time.monotonic()) * 1000)
            for socket, _ in ready:
                # An answer that comes too late belongs to no open question.
                question, yes = msgspec.msgpack.decode(socket.recv_multipart()[-1])
                if question in self.open:
                    found[self.open.pop(question)[0]] = yes is True
            if not ready:
                break
        now = time.monotonic()
        for question in [question for question, (_, until) in self.open.items() if until < now]:
            found[self.open.pop(question)[0]] = False
        return found

    def close(self) -> None:
        self.context.destroy(linger=0)


def listener(confirm):
    """Takes the place of vLLM's `_nixl_handshake_listener`. It answers the same question, and also ours."""

    def listen(encoded_data, ready_event, stop_event, host, port) -> None:
        context = zmq.Context()
        socket = make_zmq_socket(context, make_zmq_path("tcp", host, port), zmq.ROUTER, bind=True)
        socket.setsockopt(zmq.RCVTIMEO, 1000)
        ready_event.set()
        try:
            while True:
                try:
                    identity, _, message = socket.recv_multipart()
                except zmq.Again:
                    if stop_event.is_set():
                        break
                    continue
                kind, first, second = msgspec.msgpack.decode(message)
                if kind == ASK:
                    question, number = second
                    answer = (msgspec.msgpack.encode((question, type(number) is int and 0 < number < 2**64 and confirm(first, number))),)
                else:
                    assert kind == GET_META_MSG
                    answer = encoded_data[first, second], msgspec.msgpack.encode(time.perf_counter())
                socket.send_multipart((identity, b"", *answer))
        finally:
            context.destroy(linger=0)

    return listen
