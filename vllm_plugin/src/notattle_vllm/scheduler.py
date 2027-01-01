"""Lets vLLM use NoTattle's block manager.

The manager is a separate program (`plug`). It decides which request may use which block of cache
memory, and this file asks it. vLLM's own block pool is never created, so vLLM has no other place to
get a block from. `schedule` also compares the blocks in each step with the manager's answers.

This file has no proof. It has to tell the manager the truth: which user and tokens a request has,
and when a step really ended.

With async scheduling, vLLM plans a step before the one before it ended. So a request can have two steps at
once, and the manager knows both. The tokens of a step are known only when it ends.

Two vLLM processes can share the work: one reads the prompt (the sender), and the other gets the saved context and
writes the answer (the receiver). A transfer is work for the manager too. The sender's answer has a message for the
receiver, and it goes through the backend. This file adds the user, the tokens, how many blocks are public, a name for
the sender and the number of the transfer to that message. The receiver's manager compares the user and the tokens, and
accepts each number of a sender only once. Later, a transfer can start only with a message that the manager accepted for
the same request.

After the copy, the receiver asks the sender's manager whether it held the blocks until now (see confirm.py). Only with
its yes, the receiver's manager counts the blocks as filled. Without one, the request reads its prompt itself.
"""

import copy
import struct
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path

from vllm.v1.core.kv_cache_manager import KVCacheBlocks
from vllm.v1.core.kv_cache_utils import KVCacheBlock
from vllm.v1.core.sched import scheduler as vllm_scheduler
from vllm.v1.core.sched.async_scheduler import AsyncScheduler
from vllm.v1.core.single_type_kv_cache_manager import FullAttentionManager
from vllm.v1.metrics.stats import PrefixCacheStats
from vllm.v1.outputs import KVConnectorOutput
from vllm.v1.request import RequestStatus

import notattle_vllm
from notattle_vllm.checks import (
    NUMBER, PUBLIC, SENDER, SIZE, TOKENS, USER, message_problem, refuse_arguments, refuse_request,
)
from notattle_vllm.confirm import Questions, listener
from notattle_vllm.public import public_tokens

# vLLM frees a sender's blocks when it hears that the copy ended. The question of the receiver comes a little later.
GRACE = 5.0
PLUG = Path(__file__).with_name("plug")
BAD, STARTED, FOUND, GIVEN, FULL, DONE, BEGUN, UNKNOWN, REFUSED, IDLE, SENT = range(11)


class Manager:
    """Talks to the program. A question goes out in one package, and waits for the answer.

    "This work ended" and "this request stopped" need no answer at once. They wait in `later`, and go
    out before the next question, so the manager always gets all messages in the right order.
    """

    def __init__(self, blocks: int, size: int, public: list[int]) -> None:
        # In a session of its own, the program does not get the Ctrl-C that is meant for vLLM. It ends when
        # vLLM ends, because then its input ends.
        self.process = subprocess.Popen(
            [PLUG, str(blocks), str(size)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
            start_new_session=True,
        )
        self._write(self._text(public))
        # The thread that answers receivers talks to the manager too.
        self.lock = threading.RLock()
        self.later: list[bytes] = []
        self.next = 1

    def _add(self, *messages: bytes) -> None:
        with self.lock:
            self.later += messages

    def send(self, message: bytes) -> bytes:
        with self.lock:
            waiting, self.later = self.later, []
            answer = self._exchange(b"".join([*waiting, message]))
        if answer[: len(waiting)] != bytes([DONE]) * len(waiting):
            raise RuntimeError("the block manager does not know this work or this request")
        return answer[len(waiting) :]

    def _stopped(self) -> RuntimeError:
        return RuntimeError(
            f"NoTattle's block manager stopped (exit status {self.process.wait()}). vLLM stops too, because it "
            "cannot keep the users apart without the manager. Start vLLM again."
        )

    def _write(self, message: bytes) -> None:
        data = memoryview(struct.pack("<I", len(message)) + message)
        try:
            while data:
                data = data[self.process.stdin.write(data) :]
        except BrokenPipeError:
            raise self._stopped() from None

    def _exchange(self, message: bytes) -> bytes:
        self._write(message)
        (length,) = struct.unpack("<I", self.read(4))
        return self.read(length)

    def read(self, count: int) -> bytes:
        parts = []
        while count:
            part = self.process.stdout.read(count)
            if not part:
                raise self._stopped()
            parts.append(part)
            count -= len(part)
        return b"".join(parts)

    @staticmethod
    def _expect(answer: bytes, kind: int) -> None:
        if not answer or answer[0] != kind:
            raise RuntimeError(f"the block manager answered {answer[:1].hex()}, not {kind}")

    @staticmethod
    def _text(tokens: list[int]) -> bytes:
        return struct.pack(f"<I{len(tokens)}I", len(tokens), *tokens)

    def start(
        self, user: bytes, tokens: list[int], most: int, count: int, reserve: int
    ) -> tuple[int, list[int], list[int] | None]:
        """Starts a request and asks for `count` more blocks: its ticket, the reused blocks, the new blocks."""
        head = struct.pack("<BII", 1, most, len(user))
        # The manager numbers requests and work in order, and nobody else talks to it. So we know the ticket.
        more = struct.pack("<BQII", 3, self.next, count, reserve)
        answer = self.send(head + user + self._text(tokens) + more)
        self._expect(answer, STARTED)
        ticket, reused = struct.unpack_from("<QI", answer, 1)
        if ticket != self.next:
            raise RuntimeError("the block manager gave another ticket than the next one")
        self.next += 1
        at = 13 + 4 * reused
        return ticket, list(struct.unpack_from(f"<{reused}I", answer, 13)), self._given(answer[at:])

    def look(self, user: bytes, tokens: list[int], most: int) -> tuple[int, bool]:
        """How many blocks the user can reuse, and whether a running request will fill the next one."""
        answer = self.send(struct.pack("<BII", 2, most, len(user)) + user + self._text(tokens))
        self._expect(answer, FOUND)
        return struct.unpack_from("<I?", answer, 1)

    def grow(self, ticket: int, count: int, reserve: int) -> list[int] | None:
        return self._given(self.send(struct.pack("<BQII", 3, ticket, count, reserve)))

    def _given(self, answer: bytes) -> list[int] | None:
        if answer[0] == FULL:
            return None
        self._expect(answer, GIVEN)
        (given,) = struct.unpack_from("<I", answer, 1)
        return list(struct.unpack_from(f"<{given}I", answer, 5))

    def begin(self, steps: list[tuple[int, list[int], int]]) -> list[int]:
        """For each (ticket, new tokens, end): adds the tokens and starts work up to that end."""
        parts = []
        for ticket, tokens, to in steps:
            if tokens:
                parts += [struct.pack("<BQ", 4, ticket), self._text(tokens)]
            parts.append(struct.pack("<BQI", 5, ticket, to))
        answer = self.send(b"".join(parts))
        jobs, at = [], 0
        for _, tokens, _ in steps:
            if tokens:
                self._expect(answer[at:], DONE)
                at += 1
            self._expect(answer[at:], BEGUN)
            jobs.append(struct.unpack_from("<Q", answer, at + 1)[0])
            at += 9
        self.next += len(jobs)
        return jobs

    def send_blocks(self, ticket: int, count: int) -> tuple[int, bytes, list[int], int]:
        """Reserves the blocks of a request for a transfer: the number of this work, the user, the first `count` tokens, and
        how many of the blocks are public."""
        answer = self.send(struct.pack("<BQI", 10, ticket, count))
        self._expect(answer, SENT)
        self.next += 1
        job, length = struct.unpack_from("<QI", answer, 1)
        (tokens,) = struct.unpack_from("<I", answer, 13 + length)
        *text, public = struct.unpack_from(f"<{tokens + 1}I", answer, 17 + length)
        return job, answer[13 : 13 + length], text, public

    def confirm(self, number: int) -> bool:
        """Whether a transfer still holds its blocks. A yes ends it. This is the only call from another thread."""
        answer = self.send(struct.pack("<BQ", 14, number))
        if answer[0] == REFUSED:
            return False
        self._expect(answer, DONE)
        return True

    def arrive(self, job: int, sender: bytes, number: int) -> None:
        """The sender said yes, so the blocks of this transfer count as filled."""
        self._add(struct.pack("<BQI", 15, job, len(sender)) + sender + struct.pack("<Q", number))

    def receive(self, ticket: int, to: int, sender: bytes, number: int) -> int | None:
        """Starts a transfer into the blocks of a request. `None` means that no such message was accepted for it."""
        answer = self.send(struct.pack("<BQII", 11, ticket, to, len(sender)) + sender + struct.pack("<Q", number))
        if answer[0] == REFUSED:
            return None
        self._expect(answer, BEGUN)
        self.next += 1
        return struct.unpack_from("<Q", answer, 1)[0]

    def accept(
        self, user: bytes, tokens: list[int], for_user: bytes, for_tokens: list[int], public: int, sender: bytes,
        number: int,
    ) -> bool:
        """Whether a request of this user with these tokens may use a message. It never says yes twice for one message."""
        answer = self.send(
            struct.pack("<BI", 12, len(user)) + user + self._text(tokens)
            + struct.pack("<I", len(for_user)) + for_user + self._text(for_tokens)
            + struct.pack("<II", public, len(sender)) + sender + struct.pack("<Q", number)
        )
        if answer[0] == REFUSED:
            return False
        self._expect(answer, DONE)
        return True

    def discard(self, sender: bytes, number: int) -> None:
        """Gives up a message that was accepted, and that no transfer took."""
        self._add(struct.pack("<BI", 13, len(sender)) + sender + struct.pack("<Q", number))

    def text(self, ticket: int, tokens: list[int]) -> None:
        self._add(struct.pack("<BQ", 4, ticket) + self._text(tokens))

    def end(self, jobs: list[int], well: bool) -> None:
        self._add(*(struct.pack("<BQB", 6, job, well) for job in jobs))

    def stop(self, ticket: int) -> None:
        self._add(struct.pack("<BQ", 7, ticket))

    def clear(self) -> None:
        self._expect(self.send(bytes([8])), DONE)

    def idle(self) -> int:
        answer = self.send(bytes([9]))
        self._expect(answer, IDLE)
        return struct.unpack_from("<I", answer, 1)[0]

    def close(self) -> None:
        if self.process.poll() is None and self.later:
            self.idle()
        self.process.stdin.close()
        self.process.wait()


class _Held:
    """What the manager gave one request."""

    __slots__ = ("ticket", "blocks", "reused", "told")

    def __init__(self, ticket: int, blocks: list[int], told: int) -> None:
        self.ticket = ticket
        self.blocks = blocks
        self.reused = len(blocks)
        self.told = told


class _Group:
    """The one kind of block that the manager has."""

    def __init__(self, block_size: int) -> None:
        self.block_size = block_size


class _Coordinator:
    """Answers the few questions about sizes that vLLM's scheduler asks directly."""

    enable_partial_hash_hits = False

    def __init__(self, cache: "NoTattleCache") -> None:
        self.cache = cache
        # The web server tells its clients about each kind of block, and there is one.
        self.single_type_managers = (_Group(cache.size),)

    def get_num_blocks_to_allocate(self, request_id: str, num_tokens: int, **_) -> int:
        held = self.cache.held.get(request_id)
        return max(0, -(-num_tokens // self.cache.size) - (len(held.blocks) if held else 0))


class NoTattleCache:
    """Stands in for vLLM's `KVCacheManager`. A method that is missing here stops vLLM with an error."""

    # The scheduler sets it before vLLM makes the cache.
    public: list[int] = []
    mamba_shared_prefix_checkpoint = False
    reclaim_blocks = None
    # vLLM hands its own list of blocks to a connector. The one that we allow does not use it.
    block_pool = None

    def __init__(
        self, kv_cache_config, max_model_len, scheduler_block_size, hash_block_size, enable_caching=True,
        collect_stats=False, watermark=0.0, **_,
    ) -> None:
        groups = kv_cache_config.kv_cache_groups
        if len(groups) != 1 or groups[0].manager_cls is not FullAttentionManager:
            raise ValueError("NoTattle supports only models with one kind of full attention")
        if kv_cache_config.needs_kv_cache_zeroing:
            raise ValueError("NoTattle does not support models whose blocks vLLM has to wipe before their use")
        if hash_block_size != scheduler_block_size:
            raise ValueError("NoTattle needs hash blocks as large as cache blocks")
        self.size = scheduler_block_size
        self.max_model_len = max_model_len
        self.enable_caching = enable_caching
        # vLLM never uses its block 0, so our block n is its block n + 1.
        self.total = kv_cache_config.num_blocks - 1
        self.watermark = int(watermark * kv_cache_config.num_blocks)
        self.manager = Manager(self.total, self.size, self.public)
        # A manager starts to count at 1 again after each start. So the name is a new random one too.
        self.name = uuid.uuid4().hex
        self.held: dict[str, _Held] = {}
        # The blocks that the engine was told to use, for each request.
        self.sent: dict[str, list[int]] = {}
        self.empty_kv_cache_blocks = KVCacheBlocks(((),))
        # vLLM asks `defers_hit` about these blocks, and then lets the request wait for one step.
        self.unfilled = self._blocks([-1])
        self.waits = False
        # The manager's number for the transfer of each request, until vLLM says that the transfer ended.
        self.transfers: dict[str, int] = {}
        # The transfers that got a yes, until vLLM says that they ended. Only under the manager's lock.
        self.confirmed: set[int] = set()
        self.questions = Questions()
        # The sender and the number of each message that the manager accepted for a request, until its transfer starts.
        self.accepted: dict[str, tuple[bytes, int]] = {}
        self.coordinator = _Coordinator(self)
        self.stats = PrefixCacheStats() if collect_stats else None

    @staticmethod
    def _blocks(ids: list[int]) -> KVCacheBlocks:
        return KVCacheBlocks(([KVCacheBlock(block_id=i + 1) for i in ids],))

    @staticmethod
    def _user(request) -> bytes:
        return request.cache_salt.encode()

    def _most(self, request, limit=None) -> int:
        if not self.enable_caching or request.prefix_cache_hit_limit == 0:
            return 0
        return request.get_max_cache_hit_length(limit) // self.size

    def get_computed_blocks(self, request, max_cache_hit_length=None):
        most = self._most(request, max_cache_hit_length)
        count, wait = self.manager.look(self._user(request), list(request.all_token_ids), most) if most else (0, False)
        if wait:
            self.waits = True
            return self.unfilled, (count + 1) * self.size, 0
        # Only the number counts here. `allocate_slots` asks for the real blocks and holds them.
        blocks = self._blocks([-1] * count) if count else self.empty_kv_cache_blocks
        return blocks, count * self.size, 0

    def get_computed_blocks_for_connector(self, request, max_cache_hit_length=None):
        return *self.get_computed_blocks(request, max_cache_hit_length), False

    def get_num_cached_tokens(self, request) -> int:
        most = self._most(request)
        return self.manager.look(self._user(request), list(request.all_token_ids), most)[0] * self.size if most else 0

    def extend_cached_prefix(self, request, prefix: int) -> int:
        return self.get_num_cached_tokens(request)

    def defers_hit(self, blocks) -> bool:
        return blocks is self.unfilled

    def allocate_slots(
        self, request, num_new_tokens, num_new_computed_tokens=0, new_computed_blocks=None,
        num_lookahead_tokens=0, num_external_computed_tokens=0, delay_cache_blocks=False,
        num_encoder_tokens=0, full_sequence_must_fit=False, reserved_blocks=0, has_scheduled_reqs=True,
        skip_zeroing_group_ids=(),
    ):
        if bool(num_external_computed_tokens) != delay_cache_blocks or num_encoder_tokens or num_lookahead_tokens:
            raise ValueError("NoTattle does not support this vLLM feature")
        held = self.held.get(request.request_id)
        new = held is None
        if not new and num_new_computed_tokens:
            raise RuntimeError("a running request cannot reuse more blocks")
        reused = num_new_computed_tokens // self.size
        have = reused if new else len(held.blocks)
        end = request.num_computed_tokens + num_new_computed_tokens + num_external_computed_tokens
        room = min(end + num_new_tokens, self.max_model_len)
        need = max(0, -(-room // self.size) - have)
        reserve = reserved_blocks
        if has_scheduled_reqs and new:
            reserve += self.watermark
        if full_sequence_must_fit:
            whole = -(-min(request.num_tokens, self.max_model_len) // self.size) - have
            reserve = max(reserve, whole - need)
        if new:
            tokens = list(request.all_token_ids)
            ticket, blocks, given = self.manager.start(
                self._user(request), tokens, reused, need, reserve
            )
            if len(blocks) != reused:
                raise RuntimeError("the manager reused another number of blocks than it promised")
            if given is None:
                self.manager.stop(ticket)
                return None
            held = _Held(ticket, blocks, len(tokens))
        else:
            given = self.manager.grow(held.ticket, need, reserve) if need or reserve else []
            if given is None:
                return None
        held.blocks += given
        self.held[request.request_id] = held
        if num_external_computed_tokens:
            # After a whole prompt arrived, vLLM computes its last token again. So that token is no part of the transfer,
            # and nobody finds its block before that step ended.
            message = self.accepted.get(request.request_id)
            job = self.manager.receive(held.ticket, min(end, request.num_tokens - 1), *message) if message else None
            if job is None:
                raise RuntimeError("vLLM wants to fill blocks with context that was not accepted for this request")
            del self.accepted[request.request_id]
            self.transfers[request.request_id] = job
        elif request.request_id in self.accepted:
            self.unneeded(request)
        return self._blocks(given)

    def unneeded(self, request) -> None:
        """The request has all context itself, or it stopped. So the sender does not have to wait for it."""
        self.manager.discard(*self.accepted.pop(request.request_id))
        # Its yes ends the transfer there, and nobody here uses it.
        self.ask(request)

    def ask(self, request) -> None:
        """Asks the sender whether it held the blocks of this request's transfer until now."""
        message = request.kv_transfer_params
        self.questions.ask(
            request.request_id, message["remote_host"], message["remote_port"], message[SENDER], message[NUMBER]
        )

    def accept(self, request) -> bool:
        """Asks the manager whether this message is for this request and was not used before. A yes uses it."""
        message = request.kv_transfer_params
        # The manager counts the public blocks, and both sides have to mean the same blocks.
        if message[SIZE] != self.size:
            return False
        name = message[SENDER].encode(), message[NUMBER]
        # The message says whose context the sender saved, and of which tokens.
        yes = self.manager.accept(
            self._user(request), list(request.all_token_ids), message[USER].encode(), message[TOKENS],
            message[PUBLIC], *name
        )
        if yes:
            self.accepted[request.request_id] = name
        return yes

    def start_sending(self, request) -> dict:
        """Reserves the blocks of a finished request until the transfer ended. The receiver needs what it returns."""
        job, user, tokens, public = self.manager.send_blocks(
            self.held[request.request_id].ticket, request.num_computed_tokens
        )
        self.transfers[request.request_id] = job
        return {USER: user.decode(), TOKENS: tokens, PUBLIC: public, SIZE: self.size, SENDER: self.name, NUMBER: job}

    def confirm(self, name: str, number: int) -> bool:
        """Answers a receiver that copied the blocks of a transfer. Another thread calls this."""
        # After a restart, another manager uses the same numbers.
        if name != self.name:
            return False
        with self.manager.lock:
            yes = self.manager.confirm(number)
            if yes:
                self.confirmed.add(number)
        return yes

    def end_sending(self, request_id: str) -> None:
        """vLLM frees the blocks. If no receiver got a yes until now, nobody gets one."""
        number = self.transfers.pop(request_id)
        with self.manager.lock:
            if number in self.confirmed:
                self.confirmed.remove(number)
            else:
                self.manager.end([number], True)

    def end_transfer(self, request, well: bool) -> None:
        """A transfer to this process ended. It went well only if the sender said yes."""
        job = self.transfers.pop(request.request_id)
        if well:
            message = request.kv_transfer_params
            self.manager.arrive(job, message[SENDER].encode(), message[NUMBER])
        else:
            self.manager.end([job], False)

    def tell(self, request) -> None:
        """Gives the manager the tokens that it does not know yet. It fills no block whose tokens it does not know."""
        held = self.held.get(request.request_id)
        if held is not None and held.told < request.num_tokens:
            self.manager.text(held.ticket, list(request.all_token_ids[held.told :]))
            held.told = request.num_tokens

    def free(self, request) -> None:
        held = self.held.pop(request.request_id, None)
        self.sent.pop(request.request_id, None)
        # vLLM asks for a transfer only the first time that a request gets blocks. So nobody needs the message now.
        if request.request_id in self.accepted:
            self.unneeded(request)
        if held is not None:
            self.manager.stop(held.ticket)

    def pop_blocks_for_free(self, request) -> list:
        """vLLM asks for the blocks that it has to free after the running steps. The manager itself waits for them."""
        self.free(request)
        return []

    def get_blocks(self, request_id: str) -> KVCacheBlocks:
        held = self.held.get(request_id)
        if not held:
            return self.empty_kv_cache_blocks
        blocks = self._blocks(held.blocks)
        # A transfer writes to each block without a hash. So the reused ones, which others may read, need one.
        for block in blocks.blocks[0][: held.reused]:
            block.block_hash = b"reused"
        return blocks

    def get_block_ids_for_computed_tokens(self, request_id: str, num_computed_tokens: int) -> tuple[list[int], ...]:
        return (self.get_block_ids(request_id)[0][: -(-num_computed_tokens // self.size)],)

    def get_block_ids(self, request_id: str) -> tuple[list[int], ...]:
        return self.get_blocks(request_id).get_block_ids()

    def reset_prefix_cache(self) -> bool:
        self.manager.clear()
        if self.stats is not None:
            self.stats.reset = True
        return True

    @property
    def usage(self) -> float:
        return 1 - self.manager.idle() / self.total

    def record_prefix_cache_stats(self, request, num_hits: int) -> None:
        if self.stats is not None:
            self.stats.record(request.num_tokens, num_hits, preempted=request.num_preemptions > 0)

    def make_prefix_cache_stats(self):
        stats, self.stats = self.stats, PrefixCacheStats() if self.stats is not None else None
        return stats

    # Nothing to do in these: the manager learns about filled blocks from the end of a step.
    def new_step_starts(self) -> None: ...

    def cache_blocks(self, request, num_computed_tokens) -> None: ...

    def estimate_cached_tokens(self, request) -> int:
        return request.num_computed_tokens // self.size * self.size

    def finalize_partial_tail_offloads(self, request) -> list:
        return []

    def remove_skipped_blocks(self, **_) -> None: ...

    def take_events(self) -> list:
        return []

    def take_new_block_ids(self) -> list[int]:
        return []

    def take_boundary_state_offloads(self) -> dict:
        return {}

    def take_kv_cache_block_copies(self) -> tuple[list, list]:
        return [], []

    def take_mamba_prefill_checkpoints(self) -> tuple[list, list]:
        return [], []


class NoTattleScheduler(AsyncScheduler):
    """vLLM's scheduler, with NoTattle's manager in the place of vLLM's own. It works with and without async scheduling."""

    def __init__(self, vllm_config, *args, **kwargs) -> None:
        refuse_arguments(vllm_config)
        if not notattle_vllm.loaded:
            raise ValueError("vLLM did not load the plugin notattle. If VLLM_PLUGINS is set, add notattle to it.")
        NoTattleCache.public = public_tokens(vllm_config.model_config)
        # The scheduler makes its cache manager itself, so for this one call the name means ours.
        original = vllm_scheduler.KVCacheManager
        vllm_scheduler.KVCacheManager = NoTattleCache
        try:
            super().__init__(vllm_config, *args, **kwargs)
        finally:
            vllm_scheduler.KVCacheManager = original
        self._async = vllm_config.scheduler_config.async_scheduling
        # The steps that did not end yet, the oldest first, each with the manager's numbers for its work.
        self._running_steps: deque[tuple[object, list[int]]] = deque()
        self._failed_transfers: set[str] = set()
        # Received context that waits for its sender's yes, and sent context that waits for the receiver's question.
        self._unconfirmed: set[str] = set()
        self._unasked: dict[str, float] = {}
        cache = self.kv_cache_manager
        if self.connector is not None:
            self.connector.connector_scheduler._nixl_handshake_listener = listener(cache.confirm)
        notattle_vllm.logger.info(
            "NoTattle %s is on: %d blocks of %d tokens. Users share the first %d tokens of a chat with the public text.",
            notattle_vllm.__version__, cache.total, cache.size, len(cache.public) // cache.size * cache.size,
        )

    def add_request(self, request) -> None:
        # vLLM cancels such a request at once, before a step. It only tells other parts that a request was refused.
        if not request.abort_immediately:
            refuse_request(request, self.vllm_config.kv_transfer_config)
        message = request.kv_transfer_params
        if self.connector is None:
            request.kv_transfer_params = None
        elif message and message.get("do_remote_prefill") and not self._accept_message(request):
            # vLLM never sees this message, so it reads nothing, and the sender keeps the blocks for the right request.
            request.kv_transfer_params = None
            notattle_vllm.logger.warning("NoTattle: the context for %s is not used, and vLLM reads the prompt.", request.request_id)
        super().add_request(request)

    def _accept_message(self, request) -> bool:
        """Whether this request may use the message. The manager decides it, and remembers the messages that were used."""
        # The server refused such a request already. Its sender frees the blocks when their time ran out.
        if request.abort_immediately or message_problem(request.kv_transfer_params):
            return False
        return self.kv_cache_manager.accept(request)

    def _connector_finished(self, request):
        keep, message = super()._connector_finished(request)
        if keep:
            message = {**message, **self.kv_cache_manager.start_sending(request)}
        return keep, message

    def _update_from_kv_xfer_finished(self, kv_connector_output) -> None:
        cache = self.kv_cache_manager
        for request_id in kv_connector_output.finished_recving or ():
            # After a cancel, the transfer only ended. Nobody finds its blocks.
            request = self.requests[request_id]
            waits = request.status == RequestStatus.WAITING_FOR_REMOTE_KVS
            cache.end_transfer(request, waits and request_id not in self._failed_transfers)
        self._failed_transfers.clear()
        for request_id in kv_connector_output.finished_sending or ():
            cache.end_sending(request_id)
        super()._update_from_kv_xfer_finished(kv_connector_output)

    def _update_waiting_for_remote_kv(self, request) -> None:
        if request.request_id in self.failed_recving_kv_req_ids:
            # vLLM then frees the blocks and starts the request again, so it can still reuse what was there before.
            request.num_computed_tokens = 0
        super()._update_waiting_for_remote_kv(request)

    def _plan(self, *args, **kwargs):
        """vLLM's own plan for a step, which is smaller after a step in which requests had to wait.

        They all start together, and in one large step each of them would get its first token only at the end of it.
        """
        cache, most = self.kv_cache_manager, self.max_num_scheduled_tokens
        waited, cache.waits = cache.waits, False
        if waited:
            self.max_num_scheduled_tokens = min(most, max(most // 2, self.max_num_running_reqs))
        try:
            return super().schedule(*args, **kwargs)
        finally:
            self.max_num_scheduled_tokens = most

    def schedule(self, *args, **kwargs):
        output = self._plan(*args, **kwargs)
        cache = self.kv_cache_manager
        for new in output.scheduled_new_reqs:
            cache.sent[new.req_id] = list(new.block_ids[0])
        cached = output.scheduled_cached_reqs
        for request_id, blocks in zip(cached.req_ids, cached.new_block_ids, strict=True):
            if blocks is not None:
                cache.sent[request_id] = cache.sent.get(request_id, []) + list(blocks[0])
        steps = []
        for request_id in output.num_scheduled_tokens:
            held, request = cache.held[request_id], self.requests[request_id]
            if cache.sent[request_id] != [i + 1 for i in held.blocks]:
                raise RuntimeError("vLLM wants to use a block that the manager did not give to this request")
            steps.append((held.ticket, list(request.all_token_ids[held.told :]), request.num_computed_tokens))
            held.told = request.num_tokens
        self._running_steps.append((output, cache.manager.begin(steps) if steps else []))
        return output

    def _update_after_schedule(self, scheduler_output) -> None:
        # Only this method differs between vLLM's two schedulers.
        kind = AsyncScheduler if self._async else vllm_scheduler.Scheduler
        kind._update_after_schedule(self, scheduler_output)

    def _request_blocks_can_be_freed(self, request) -> bool:
        # vLLM stops a running request if it needs the blocks at once. The manager keeps them until no step writes to
        # them, so vLLM would stop more and more requests and still get none. It has to wait for the step first.
        return request.num_in_flight_tokens == 0

    def _free_request_blocks(self, request) -> None:
        # The manager itself waits for the steps that still run.
        self.kv_cache_manager.free(request)

    def update_from_output(self, scheduler_output, model_runner_output):
        output, jobs = self._running_steps.popleft()
        if output is not scheduler_output:
            raise RuntimeError("vLLM ended another step than the oldest one")
        cache = self.kv_cache_manager
        if jobs:
            for request_id in scheduler_output.num_scheduled_tokens:
                if request_id in self.requests:
                    cache.tell(self.requests[request_id])
            cache.manager.end(jobs, True)
        if transfers := model_runner_output.kv_connector_output:
            broken = {block - 1 for block in transfers.invalid_block_ids or ()}
            self._failed_transfers |= set(transfers.failed_recving or ()) | {
                name for name in transfers.finished_recving or ()
                if name in cache.held and broken & set(cache.held[name].blocks)
            }
        if self.connector is not None:
            model_runner_output = self._confirm(model_runner_output)
        return super().update_from_output(scheduler_output, model_runner_output)

    def _confirm(self, output):
        """vLLM hears that a transfer ended only after the two managers agreed about it."""
        cache, found, now = self.kv_cache_manager, output.kv_connector_output, time.monotonic()
        if not found and not self._unconfirmed and not self._unasked:
            return output
        found = copy.copy(found) if found else KVConnectorOutput()
        received = set()
        for name in found.finished_recving or ():
            # The sender frees its blocks after this question, also if nobody here needs them now.
            cache.ask(self.requests[name])
            waits = self.requests[name].status == RequestStatus.WAITING_FOR_REMOTE_KVS
            (self._unconfirmed if waits and name not in self._failed_transfers else received).add(name)
        for name, yes in cache.questions.answers(wait=bool(found.finished_recving)).items():
            if name in self._unconfirmed:
                self._unconfirmed.remove(name)
                received.add(name)
                if not yes:
                    self._read_again(name)
        for name in found.finished_sending or ():
            self._unasked[name] = now + GRACE
        sent = {name for name, end in self._unasked.items() if end < now or cache.transfers[name] in cache.confirmed}
        for name in sent:
            del self._unasked[name]
        found.finished_recving, found.finished_sending = received, sent
        output = copy.copy(output)
        output.kv_connector_output = found
        return output

    def _read_again(self, name: str) -> None:
        """The sender did not say yes. So the request reads its prompt, also if vLLM gives an error after a failed copy.

        With `n`=2, two requests share one message, and only one of them can get the yes.
        """
        notattle_vllm.logger.warning("NoTattle: the sender did not confirm the context for %s, so vLLM reads the prompt.", name)
        self._failed_transfers.add(name)
        request = self.requests[name]
        if request.status == RequestStatus.WAITING_FOR_REMOTE_KVS:
            request.num_computed_tokens = 0
            self._refresh_queued_workload(request)
            self.failed_recving_kv_req_ids.add(name)
            request.has_failed_kv_load = True

    def shutdown(self) -> None:
        super().shutdown()
        self.kv_cache_manager.questions.close()
        self.kv_cache_manager.manager.close()
