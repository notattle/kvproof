"""Finds out which parts of vLLM changed that the adapter needs: `parts.py [FOLDER]`.

PARTS says what the adapter uses or replaces, and what it assumes about that. parts.txt has a fingerprint of the code of
each one, from the version of vLLM that we read and tested. If a part changed, read it again, and see whether the assumption
is still true. Then write the new fingerprints with `parts.py write [FOLDER]`.

FOLDER has the source of vLLM. Without it, this reads the installed one. It never runs code of vLLM. A comment or a
description in the code does not count as a change. Use Python 3.12, because others can give other fingerprints.
"""

import ast
import hashlib
import importlib.util
import sys
from pathlib import Path

CORE, NIXL = "v1/core", "distributed/kv_transfer/kv_connector/v1/nixl"
# A file and a name in it: what we assume. A class stands for each of its methods.
PARTS = {
    f"{CORE}/kv_cache_manager.py:KVCacheManager": "NoTattleCache takes its place. It has every method that the scheduler calls, and each one gives the same kind of answer.",
    f"{CORE}/kv_cache_manager.py:KVCacheBlocks": "One tuple of blocks for each kind of attention. get_block_ids gives the numbers.",
    f"{CORE}/kv_cache_utils.py:KVCacheBlock": "It has a number, and a block_hash that marks a block that a transfer must not write to. Block 0 is never used.",
    "v1/kv_cache_interface.py:KVCacheConfig": "It names the kinds of attention, the number of blocks, and whether vLLM has to wipe them.",
    f"{CORE}/sched/scheduler.py:Scheduler": "It makes its cache manager by the name KVCacheManager in its own file, gets blocks from nowhere else, and gives each block back through the methods that we replace. Requests change their state only here.",
    f"{CORE}/sched/async_scheduler.py:AsyncScheduler": "It differs from Scheduler only in how it counts the tokens of a step that did not end yet.",
    f"{CORE}/sched/output.py:SchedulerOutput": "A plan has each request of a step and all blocks that it may use.",
    f"{CORE}/sched/output.py:NewRequestData": "block_ids has all blocks of a new request.",
    f"{CORE}/sched/output.py:CachedRequestData": "new_block_ids has only the blocks that are new.",
    f"{CORE}/single_type_kv_cache_manager.py:FullAttentionManager": "It means that a token looks at all tokens before it.",
    "v1/request.py:Request": "It has the user (cache_salt), all tokens, and how many of them are computed. A failed or stopped request keeps none of its blocks.",
    "v1/request.py:RequestStatus": "WAITING_FOR_REMOTE_KVS means that a transfer still runs and nobody cancelled the request.",
    "v1/metrics/stats.py:PrefixCacheStats": "It only counts.",
    "v1/engine/core.py:EngineCore.step": "It gives a step to update_from_output only after the step ended.",
    "v1/engine/core.py:EngineCore.step_with_batch_queue": "It ends the steps in the order in which they began.",
    "v1/engine/core.py:EngineCore.reset_prefix_cache": "It goes to the scheduler.",
    "v1/engine/core.py:EngineCore._process_aborts_queue": "A cancel goes through the scheduler.",
    "v1/engine/core.py:EngineCore.shutdown": "It calls the scheduler's shutdown.",
    "v1/worker/gpu/async_utils.py:AsyncOutput": "On a GPU, a step ends when an event says so. That event comes after all writes of the step to the cache.",
    "v1/engine/input_processor.py:InputProcessor.__init__": "The web server makes one before it takes requests.",
    "v1/engine/input_processor.py:InputProcessor.process_inputs": "Each request of the web server goes through it, and an error here gives the client a status 400.",
    "v1/engine/async_llm.py:AsyncLLM.generate": "Each answer of the web server comes from it.",
    "renderers/hf.py:safe_apply_chat_template": "It turns a chat into tokens in the same way for a request and for the public text.",
    "config/kv_transfer.py:KVTransferConfig": "refuse_arguments knows each setting that changes how a transfer works.",
    "config/scheduler.py:SchedulerConfig": "refuse_arguments knows each setting that changes who may use a block or when.",
    f"{NIXL}/connector.py:NixlBaseConnector": "It only passes calls on.",
    f"{NIXL}/connector.py:NixlPullConnector": "It is the pull mode, and NixlConnector means this one by default.",
    f"{NIXL}/base_scheduler.py:NixlBaseConnectorScheduler": "The sender keeps the blocks until it is told that the transfer ended or its time ran out. The message has the fields that message_problem looks at.",
    f"{NIXL}/pull_scheduler.py:NixlPullConnectorScheduler": "It pairs the blocks of both sides from the end, and the receiver writes only to blocks without a block_hash.",
    f"{NIXL}/base_worker.py:NixlBaseConnectorWorker": "It says that a transfer ended only after NIXL said so, and names each failed one.",
    f"{NIXL}/pull_worker.py:NixlPullConnectorWorker": "It does not read after the time ran out, and throws away what came too late.",
}
KNOWN = Path(__file__).with_name("parts.txt")


def fingerprint(node: ast.AST) -> str:
    for one in ast.walk(node):
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and ast.get_docstring(one) is not None:
            one.body = one.body[1:] or [ast.Pass()]
    return hashlib.sha256(ast.unparse(node).encode()).hexdigest()[:16]


def find(folder: Path, part: str) -> dict[str, str]:
    """The fingerprint of a function, or one for each method of a class and one for the rest of it."""
    file, _, name = part.partition(":")
    path = folder / file
    if not path.exists():
        return {}
    body, found = ast.parse(path.read_text(encoding="utf-8")).body, None
    for step in name.split("."):
        # A function can have several forms, for the type checker or in an `if`. The last one counts.
        found = next((one for one in reversed(body) if getattr(one, "name", None) == step), None)
        if found is None:
            return {}
        body = found.body
    if not isinstance(found, ast.ClassDef):
        return {part: fingerprint(found)}
    methods = {}
    for one in found.body:
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            methods.setdefault(one.name, []).append(one)
    rest = [one for one in found.body if not isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef)]
    prints = {f"{part}.{name}": fingerprint(ast.Module(forms, [])) for name, forms in methods.items()}
    found.body = rest or [ast.Pass()]
    return {part: fingerprint(found), **prints}


def main(arguments: list[str]) -> None:
    write = arguments[:1] == ["write"]
    folder = Path(arguments[write]) if arguments[write:] else Path(importlib.util.find_spec("vllm").origin).parent
    now = {part: find(folder, part) for part in PARTS}
    if write:
        assert all(now.values()), [part for part, found in now.items() if not found]
        KNOWN.write_text("".join(f"{name} {value}\n" for found in now.values() for name, value in found.items()))
        return
    known = dict(line.split() for line in KNOWN.read_text().splitlines())
    changed = 0
    for part, found in now.items():
        old = {name: value for name, value in known.items() if name == part or name.startswith(part + ".")}
        if found == old:
            continue
        changed += 1
        print(f"{part}\n  We assume: {PARTS[part]}")
        if not found:
            print("  It is gone, or it has another name")
            continue
        for word, names in (
            ("gone", old.keys() - found), ("added", found.keys() - old),
            ("changed", {name for name in old.keys() & found if old[name] != found[name]}),
        ):
            if names:
                print(f"  {word}: " + ", ".join(sorted(name.removeprefix(part).lstrip(".") or "the part itself" for name in names)))
    if changed:
        sys.exit(f"{changed} of {len(PARTS)} parts of vLLM that the adapter needs are not as we know them. Read them, and see parts.py.")
    print(f"vLLM: all {len(PARTS)} parts that the adapter needs are as we know them, with {len(known)} fingerprints")


if __name__ == "__main__":
    main(sys.argv[1:])
