"""Lets vLLM plan a step ahead on a CPU too, for the tests: import it before vLLM starts.

On a GPU, vLLM plans the next step while the last one still runs ("async scheduling"). On a CPU it turns that off by
itself. Its CPU worker can do it, so with this file the tests see overlapping steps without a GPU.
With NOTATTLE_SYNC in the environment, the tests run with --no-async-scheduling instead.

`overlap.py serve MODEL ...` is `vllm serve MODEL ...` with this change.
"""

import os
import sys

from vllm.platforms.cpu import CpuPlatform

ASYNC = "NOTATTLE_SYNC" not in os.environ
_original = CpuPlatform.check_and_update_config.__func__


def _keep(cls, config) -> None:
    wanted = config.scheduler_config.async_scheduling
    _original(cls, config)
    config.scheduler_config.async_scheduling = wanted


CpuPlatform.check_and_update_config = classmethod(_keep)

if __name__ == "__main__":
    from vllm.entrypoints.cli.main import main

    sys.argv[0] = "vllm"
    main()
