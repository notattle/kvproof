"""NoTattle for vLLM: saved context that cannot leak between users.

    vllm serve MODEL --scheduler-cls notattle_vllm.NoTattleScheduler --no-async-scheduling

vLLM calls `load` in each of its processes, before it does anything else.
"""

import importlib.metadata
import logging

__version__ = "0.1.0"
VLLM = "0.36.0"
SCHEDULER = "notattle_vllm.NoTattleScheduler"

# Below this name, vLLM prints a message in its own form.
logger = logging.getLogger("vllm.notattle")
loaded = False


def right_version() -> None:
    found = importlib.metadata.version("vllm")
    # The version for a CPU is called 0.36.0+cpu.
    if found.partition("+")[0] != VLLM:
        raise ImportError(f"NoTattle {__version__} needs vLLM {VLLM}, because we tested only this version. It found vLLM {found}.")


def load() -> None:
    """Lets the web server refuse a request that the scheduler cannot take, with an error for the client."""
    global loaded
    try:
        right_version()
    except ImportError as error:
        # vLLM without our scheduler still works. With it, the import of the scheduler fails.
        logger.error("NoTattle is off. %s", error)
        return
    from notattle_vllm.checks import check_each_request

    check_each_request()
    loaded = True


def __getattr__(name: str):
    if name != "NoTattleScheduler":
        raise AttributeError(name)
    right_version()
    from notattle_vllm.scheduler import NoTattleScheduler

    return NoTattleScheduler
