"""Watches the real cache memory of two vLLM processes that share the work: `pair_memory.py MODEL`.

- Receiver: only a running step and a running transfer may change blocks, and only their own.
- Sender: while it sends blocks, nothing changes them, and no other request gets them.
- What arrived is what was sent: the blocks of both sides have the same sums.

Then it makes mistakes on purpose, and has to notice each one.
"""

import multiprocessing
import os
import sys
import time
import traceback

os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "1")
os.environ.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")
os.environ.setdefault("VLLM_NO_USAGE_STATS", "1")

MODEL = sys.argv[1] if len(sys.argv) > 1 else ""
ANSWER = 24


class Watch:
    """Looks at all blocks at the start and the end of each step, and at the start and the end of each transfer."""

    def __init__(self, scheduler, memory):
        self.cache, self.memory = scheduler.kv_cache_manager, memory
        self.last, self.steps, self.sums = memory.settled(), [], {}
        self.loads: dict[str, list[int]] = {}
        self.sends: dict[str, tuple[list[int], object]] = {}
        self.may = set()
        self.wrong, self.aimed, self.moved, self.early = [], 0, 0, 0
        self.arrived = self.sent = self.looks = self.failed = self.bad = 0

    def confirmed(self) -> None:
        """After the yes for a receiver, the manager can give the blocks away. vLLM hears about it only later."""
        for name in [name for name in self.sends if self.cache.transfers.get(name) in self.cache.confirmed]:
            del self.sends[name]

    def look(self) -> None:
        self.confirmed()
        now = self.memory.now()
        may = set().union(*(own for _, own in self.steps), *self.loads.values())
        # vLLM uses its block 0 as a place for padding.
        self.wrong += sorted(self.memory.changed(self.last, now) - self.may - may - {0})
        for blocks, sums in self.sends.values():
            self.moved += int((now[blocks] != sums).any())
        self.last, self.may, self.looks = now, may, self.looks + 1

    def busy(self, name: str) -> set[int]:
        """The blocks of all transfers of other requests."""
        self.confirmed()
        return set().union(*(b for n, b in self.loads.items() if n != name), *(b for n, (b, _) in self.sends.items() if n != name))

    def step(self, new: dict[str, set[int]]) -> None:
        self.look()
        self.steps.append((new, set().union(*new.values())))
        self.may |= self.steps[-1][1]
        self.early += sum(len(blocks & self.busy(name)) for name, blocks in new.items())

    def ended(self) -> None:
        self.look()
        self.steps.pop(0)

    def load(self, name: str, blocks: list[int]) -> None:
        self.loads[name] = blocks
        self.may |= set(blocks)
        self.early += len(set(blocks) & self.busy(name))

    def aim(self, name: str, blocks: list[int]) -> None:
        """vLLM told NIXL to write to these blocks."""
        self.aimed += len(set(blocks) - set(self.loads.get(name, [])))

    def loaded(self, name: str) -> None:
        self.look()
        blocks = self.loads.pop(name)
        self.sums[name] = self.last[blocks].tolist()
        self.arrived += len(blocks)

    def send(self, name: str, blocks: list[int]) -> None:
        self.look()
        self.sends[name] = (blocks, self.last[blocks].clone())
        self.sums[name] = self.last[blocks].tolist()
        self.sent += len(blocks)

    def freed(self, name: str) -> None:
        """vLLM says that the transfer ended."""
        self.look()
        self.sends.pop(name, None)


def side(role: str, pipe, blocks: int) -> None:
    try:
        run_side(role, pipe, blocks)
    except BaseException:
        pipe.send(("error", traceback.format_exc(), None))
        raise


def run_side(role: str, pipe, blocks: int) -> None:
    os.environ["VLLM_NIXL_SIDE_CHANNEL_PORT"] = "5700" if role == "kv_producer" else "5701"
    os.environ["VLLM_CPU_OMP_THREADS_BIND"] = os.environ["CUDA_VISIBLE_DEVICES"] = "0" if role == "kv_producer" else "1"
    import torch
    from vllm import LLM, SamplingParams
    from vllm.config import KVTransferConfig
    from vllm.inputs import TokensPrompt
    from vllm.sampling_params import RequestOutputKind

    import faults
    import memory as whole
    from notattle_vllm import NoTattleScheduler

    whole.BLOCKS = blocks
    size = whole.SIZE
    llm = LLM(
        model=MODEL, dtype="float32", max_model_len=1024, block_size=size, max_num_seqs=16, seed=0,
        num_gpu_blocks_override=blocks, enable_prefix_caching=True, async_scheduling=whole.ASYNC, scheduler_cls=NoTattleScheduler,
        **({"gpu_memory_utilization": 0.4} if torch.cuda.is_available() else {}),
        kv_transfer_config=KVTransferConfig(
            kv_connector="NixlConnector", kv_role=role, kv_buffer_device="cuda" if torch.cuda.is_available() else "cpu", kv_load_failure_policy="recompute",
            kv_connector_extra_config={"kv_lease_duration": 30},
        ),
    )
    engine = llm.llm_engine
    core = engine.engine_core.engine_core
    scheduler = core.scheduler
    cache = scheduler.kv_cache_manager
    memory = whole.Memory(core.model_executor.driver_worker.worker.model_runner)
    watch = Watch(scheduler, memory)
    schedule, update, finished = scheduler.schedule, scheduler.update_from_output, scheduler._update_from_kv_xfer_finished
    allocate, start_sending = cache.allocate_slots, cache.start_sending
    mistakes: set[str] = set()

    def loading(name: str) -> list[int]:
        held = cache.held[name]
        return [b + 1 for b in held.blocks[held.reused :]]

    def watched_schedule(*args, **kwargs):
        output = schedule(*args, **kwargs)
        new = {}
        for name, count in output.num_scheduled_tokens.items():
            end = scheduler.requests[name].num_computed_tokens
            new[name] = set(cache.sent[name][(end - count) // size : -(-end // size)])
        if new:
            watch.step(new)
        for name, load in output.kv_connector_metadata.reqs_to_recv.items():
            if any(load.local_block_ids):
                watch.aim(name, load.local_block_ids[0])
        return output

    def watched_update(output, result):
        if output.num_scheduled_tokens:
            watch.ended()
        else:
            watch.look()
        return update(output, result)

    def watched_allocate(request, *args, **kwargs):
        before = request.request_id in cache.transfers
        given = allocate(request, *args, **kwargs)
        if not before and request.request_id in cache.transfers:
            watch.load(request.request_id, loading(request.request_id))
            if "forget the reused blocks" in mistakes:
                cache.held[request.request_id].reused = 0
        return given

    def watched_sending(request):
        facts = start_sending(request)
        name = request.request_id
        watch.send(name, [b + 1 for b in cache.held[name].blocks[: -(-request.num_computed_tokens // size)]])
        if "free too early" in mistakes:
            # The adapter says at once that the transfer ended, and that the request stopped.
            cache.end_sending = cache.transfers.pop
            cache.manager.end([cache.transfers[name]], True)
            cache.free(request)
        return facts

    def watched_finished(output):
        for name in output.finished_recving or ():
            if name in watch.loads:
                watch.loaded(name)
        for name in output.finished_sending or ():
            watch.freed(name)
        failed = [name for name in scheduler._failed_transfers if name in cache.held]
        if "a failure counts as good" in mistakes:
            scheduler._failed_transfers.clear()
        finished(output)
        for name in failed:
            request = scheduler.requests[name]
            found, _ = cache.manager.look(request.cache_salt.encode(), list(request.all_token_ids), 100)
            watch.failed, watch.bad = watch.failed + 1, watch.bad + found - cache.held[name].reused

    scheduler.schedule, scheduler.update_from_output = watched_schedule, watched_update
    scheduler._update_from_kv_xfer_finished = watched_finished
    cache.allocate_slots, cache.start_sending = watched_allocate, watched_sending
    pipe.send(("ready", role, None))
    names: dict[str, str] = {}
    while True:
        while pipe.poll(0 if engine.has_unfinished_requests() or core.scheduler.has_requests() else 0.02):
            order, value = pipe.recv()
            if order == "add":
                name, user, tokens, length, message = value
                # Without FINAL_ONLY, vLLM also gives the unfinished answer after each step.
                params = SamplingParams(
                    output_kind=RequestOutputKind.FINAL_ONLY, temperature=0, max_tokens=length, ignore_eos=True,
                    extra_args={"kv_transfer_params": message} if message else None,
                )
                engine.add_request(name, TokensPrompt(prompt_token_ids=tokens, cache_salt=user), params)
            elif order == "abort":
                engine.abort_request([value])
            elif order == "faults":
                faults.orders = value
            elif order == "mistake":
                mistakes.clear()
                mistakes.add(value)
            elif order == "write":
                # A write that nobody asked for, into this block or into one that nobody uses.
                used = set().union(*(held.blocks for held in cache.held.values())) | {b - 1 for own in watch.loads.values() for b in own}
                value = value or max(set(range(cache.total)) - used) + 1
                watch.look()
                memory.write(value)
                watch.look()
                pipe.send(("wrote", value, None))
            elif order == "numbers":
                numbers = {key: getattr(watch, key) for key in ("wrong", "aimed", "moved", "early", "arrived", "sent", "looks", "failed", "bad", "sums")}
                numbers |= {"idle": cache.manager.idle(), "total": cache.total, "open": len(cache.transfers)}
                pipe.send(("numbers", numbers, None))
                watch.wrong, watch.sums = [], {}
                watch.aimed = watch.moved = watch.early = watch.arrived = watch.sent = watch.looks = watch.failed = watch.bad = 0
            elif order == "clear":
                llm.reset_prefix_cache()
            elif order == "stop":
                return
        for answer in engine.step():
            names.pop(answer.request_id, None)
            pipe.send(("answer", answer.request_id, (list(answer.outputs[0].token_ids), answer.kv_transfer_params)))
        if not engine.has_unfinished_requests():
            time.sleep(0.002)


class Side:
    def __init__(self, role: str, blocks: int):
        context = multiprocessing.get_context("spawn")
        self.pipe, other = context.Pipe()
        self.process = context.Process(target=side, args=(role, other, blocks), daemon=True)
        self.process.start()
        self.answers: dict[str, tuple[list[int], dict | None]] = {}

    def next(self, seconds: float = 300):
        assert self.pipe.poll(seconds), "no answer from a vLLM process"
        kind, name, value = self.pipe.recv()
        assert kind != "error", name
        if kind == "answer":
            self.answers[name] = value
        return kind, name

    def tell(self, order: str, value=None) -> None:
        self.pipe.send((order, value))

    def ask(self, order: str, value=None):
        self.tell(order, value)
        while (got := self.next())[0] == "answer":
            pass
        return got[1]

    def wait(self, name: str) -> tuple[list[int], dict | None]:
        while name not in self.answers:
            self.next()
        return self.answers.pop(name)


def text(user: str, number: int, length: int = 300) -> list[int]:
    """The requests of a user share 100 tokens."""
    start = sum(map(ord, user))
    return [1000 + (start * 31 + k * 17) % 30000 for k in range(100)] + [1000 + (number * 7919 + k * 101) % 30000 for k in range(length - 100)]


def main() -> None:
    sender, receiver = Side("kv_producer", 100), Side("kv_consumer", 100)
    for one in (sender, receiver):
        assert one.next(600)[0] == "ready"
    both = {"sender": sender, "receiver": receiver}

    def send(name: str, user: str, tokens: list[int]) -> dict:
        sender.tell("add", (name, user, tokens, 1, {"do_remote_decode": True, "do_remote_prefill": False}))
        return sender.wait(name)[1]

    def quiet() -> dict[str, dict]:
        """Waits until each block is free again, and returns the numbers since the last time."""
        total: dict[str, dict] = {}
        for name, one in both.items():
            for _ in range(900):
                numbers = one.ask("numbers")
                if name in total:
                    for key in ("wrong", "aimed", "moved", "early", "arrived", "sent", "looks", "failed", "bad"):
                        numbers[key] += total[name][key]
                    numbers["sums"] = {**total[name]["sums"], **numbers["sums"]}
                total[name] = numbers
                if not numbers["open"] and numbers["idle"] == numbers["total"]:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError(f"blocks of the {name} stay reserved: { {k: v for k, v in numbers.items() if k != 'sums'} }")
        return total

    # 24 requests of three users, and some cancels while a transfer runs.
    jobs = {f"r{n}": (("ana", "ben", "carl")[n % 3], text(("ana", "ben", "carl")[n % 3], n)) for n in range(24)}
    receiver.tell("faults", {"slow": 0.3})
    for name, (user, tokens) in jobs.items():
        receiver.tell("add", (name, user, tokens, ANSWER, send(name, user, tokens)))
        if int(name[1:]) % 6 == 5:
            time.sleep(0.1)
            receiver.tell("abort", name)
    left = {name: job for name, job in jobs.items() if int(name[1:]) % 6 != 5}
    answers = {name: receiver.wait(name)[0] for name in left}
    receiver.tell("faults", {})
    numbers = quiet()
    s, r = numbers["sender"], numbers["receiver"]
    same = sum(sent[-len(got) :] == got for name, got in r["sums"].items() for key, sent in s["sums"].items() if key.split("-")[0] == name.split("-")[0])
    print(f"memory of both: {len(jobs)} transfers and 4 cancels. The sender sent {s['sent']} blocks, and {r['arrived']} arrived")
    print(f"memory of both: receiver: {len(r['wrong'])} blocks changed that no step and no transfer of theirs writes, {r['early']} went to a new use too early")
    print(f"memory of both: sender: {s['moved']} changes of blocks that it was sending, {s['early']} went to a new use too early, {len(s['wrong'])} other wrong changes")
    print(f"memory of both: {same} of {len(r['sums'])} transfers brought exactly what the sender had")
    for one in (s, r):
        assert not one["wrong"] and not one["aimed"] and not one["moved"] and not one["early"] and one["idle"] == one["total"] and one["looks"] > 50, {key: value for key, value in one.items() if key != "sums"}
    assert r["arrived"] > 100 and same == len(r["sums"]) >= len(jobs) - 4
    # The same answers without a transfer.
    receiver.tell("clear")
    for name, (user, tokens) in left.items():
        receiver.tell("add", (f"alone-{name}", f"alone-{user}", tokens, ANSWER, None))
    alone = {name: receiver.wait(f"alone-{name}")[0] for name in left}
    assert {len(one) for one in (*answers.values(), *alone.values())} == {ANSWER}, "an answer is not complete"
    equal = sum(alone[name] == answers[name] for name in left)
    print(f"memory of both: {equal} of {len(left)} answers are the same as without a transfer")
    assert equal == len(left)
    quiet()

    # Wrong writes of our own: into another block while a transfer runs, and into its block after the end.
    receiver.tell("clear")
    receiver.tell("faults", {"slow": 1})
    tokens = text("dora", 90)
    receiver.tell("add", ("dora", "dora", tokens, 1, send("dora", "dora", tokens)))
    time.sleep(0.3)
    one = receiver.ask("write")
    receiver.wait("dora")
    receiver.tell("faults", {})
    first = quiet()["receiver"]["wrong"]
    two = receiver.ask("write")
    late = quiet()["receiver"]["wrong"]
    assert first == [one] and late == [two], (first, one, late, two)
    sender.tell("add", ("eva", "eva", text("eva", 91), 1, {"do_remote_decode": True, "do_remote_prefill": False}))
    message = sender.wait("eva")[1]
    sender.ask("write", message["remote_block_ids"][0][0])
    assert sender.ask("numbers")["moved"], "the test does not notice a write into a block that is being sent"
    receiver.tell("add", ("eva", "eva", text("eva", 91), 1, message))
    receiver.wait("eva")
    quiet()
    print("memory of both: the test notices a wrong write during a transfer, a late one after it, and one into a block that is being sent")

    # Transfers that fail, first with the right adapter, and then with one that calls them good.
    for mistake in (None, "a failure counts as good"):
        if mistake:
            receiver.tell("mistake", mistake)
        receiver.tell("faults", {"fail": True})
        name = "wrong" if mistake else "right"
        tokens = text(name, 95)
        receiver.tell("add", (name, name, tokens, 1, send(name, name, tokens)))
        receiver.wait(name)
        numbers = quiet()["receiver"]
        assert numbers["failed"] == 1 and (numbers["bad"] > 0) == bool(mistake), numbers
        print(f"memory of both: after a failed transfer, {numbers['bad']} of its blocks can be found"
              + (" with an adapter that calls the transfer good, and the test notices it" if mistake else ""))
    receiver.tell("faults", {})
    receiver.tell("mistake", None)

    # More mistakes in the adapter.
    receiver.tell("clear")
    receiver.tell("mistake", "forget the reused blocks")
    for n in (92, 93):
        tokens = text("ana", n)
        receiver.tell("add", (f"f{n}", "ana", tokens, 1, send(f"f{n}", "ana", tokens)))
        receiver.wait(f"f{n}")
    aimed = quiet()["receiver"]["aimed"]
    assert aimed == 3, aimed
    print(f"memory of both: with an adapter that does not mark the reused blocks, a transfer writes to {aimed} blocks that others may read, and the test notices it")
    sender.tell("mistake", "free too early")
    message = send("gone", "ana", text("ana", 94))
    for n in range(12):
        sender.tell("add", (f"n{n}", "ben", text("ben", 200 + n), 1, None))
    for n in range(12):
        sender.wait(f"n{n}")
    numbers = sender.ask("numbers")
    assert numbers["moved"] and numbers["early"], numbers
    print(f"memory of both: with an adapter that frees the blocks when a transfer starts, {numbers['early']} of them went to a new use, and the test notices it")
    for one in both.values():
        one.tell("stop")
    print("pair_memory.py: all tests passed")


if __name__ == "__main__":
    main()
