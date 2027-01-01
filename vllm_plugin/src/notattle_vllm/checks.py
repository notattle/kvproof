"""Says what NoTattle cannot do: for the arguments of vLLM at the start, and for each request."""

from vllm.exceptions import VLLMValidationError
from vllm.platforms import current_platform
from vllm.v1.engine.async_llm import AsyncLLM
from vllm.v1.engine.input_processor import InputProcessor

from notattle_vllm import SCHEDULER, __version__, logger
from notattle_vllm.public import public_text


# What this package adds to the message from the sender of saved context to its receiver.
USER, TOKENS = "notattle_user", "notattle_tokens"
PUBLIC, SIZE = "notattle_public", "notattle_block_size"
SENDER, NUMBER = "notattle_sender", "notattle_number"


def _other_connector(transfer, parallel) -> bool:
    """Only one kind of transfer is tested: the receiver reads the sender's memory with NIXL."""
    extra = transfer.kv_connector_extra_config
    return (
        transfer.kv_connector not in ("NixlConnector", "NixlPullConnector")
        or transfer.kv_connector_module_path is not None
        or extra.get("transfer_mode", "pull") != "pull"
        or transfer.kv_role not in ("kv_producer", "kv_consumer")
        or bool(extra.get("bidirectional_kv_xfer"))
        or transfer.enable_permute_local_kv
        or transfer.enable_kv_checksum
        or parallel.tensor_parallel_size > 1
    )


def refuse_arguments(config) -> None:
    parallel, scheduler, transfer = config.parallel_config, config.scheduler_config, config.kv_transfer_config
    found = [
        name
        for name, used in {
            "more than 2 steps at once (--async-scheduling-depth)": scheduler.async_scheduling and scheduler.async_scheduling_depth > 2,
            "this KV connector (only NixlConnector in pull mode, as kv_producer or kv_consumer, on one GPU each)":
                transfer is not None and _other_connector(transfer, parallel),
            # If a prompt is read in parts that end in the middle of a block, answers of plain vLLM are wrong with it (see pair.py).
            # We think that vLLM does not copy the rest of such a block, and sends what was there before.
            'transfers through normal memory on a GPU ("kv_buffer_device": "cpu")':
                transfer is not None and transfer.kv_buffer_device == "cpu" and current_platform.device_type != "cpu",
            "speculative decoding": config.speculative_config is not None,
            "LoRA": config.lora_config is not None,
            "pipeline parallelism": parallel.pipeline_parallel_size > 1,
            "data parallelism": parallel.data_parallel_size > 1,
            "KV cache events": config.kv_events_config is not None and config.kv_events_config.enable_kv_cache_events,
        }.items()
        if used
    ]
    if found:
        raise ValueError("NoTattle does not support " + ", ".join(found))


def refuse_user(user: str | None) -> None:
    if not user:
        raise VLLMValidationError("NoTattle needs to know the user: set cache_salt to the user's ID", parameter="cache_salt")
    try:
        user.encode()
    except UnicodeEncodeError:
        raise VLLMValidationError("cache_salt is no valid text", parameter="cache_salt") from None


def _number(value, limit: int) -> bool:
    return type(value) is int and 0 <= value < limit


def message_problem(message) -> str | None:
    """Says what is wrong with the message of a sender. The backend carries it, so it can be anything."""
    if not isinstance(message, dict):
        return "kv_transfer_params is no object"
    if not isinstance(message.get(USER), str) or not isinstance(message.get(TOKENS), list):
        return f"kv_transfer_params has no {USER} or no {TOKENS}. The sender has to use NoTattle too"
    # The manager remembers each message that was used by these two.
    if not isinstance(message.get(SENDER), str) or not _number(message.get(NUMBER), 2**64) or not message[NUMBER]:
        return f"kv_transfer_params has no {SENDER} or no {NUMBER}. The sender has to use the same NoTattle too"
    if not _number(message.get(PUBLIC), 2**32) or not _number(message.get(SIZE), 2**32):
        return f"kv_transfer_params has no {PUBLIC} or no {SIZE}. The sender has to use the same NoTattle too"
    tokens, groups = message[TOKENS], message.get("remote_block_ids")
    if not tokens or not all(_number(token, 2**32) for token in tokens) or message.get("remote_num_tokens") != len(tokens):
        return f"{TOKENS} is not the text of this transfer"
    if not isinstance(groups, list | tuple) or len(groups) != 1 or not isinstance(groups[0], list | tuple):
        return "remote_block_ids is no list with one list of blocks"
    if not groups[0] or not all(_number(block, 2**32) for block in groups[0]):
        return "remote_block_ids has something else than blocks"
    if not all(isinstance(message.get(name), str) for name in ("remote_engine_id", "remote_request_id", "remote_host")):
        return "kv_transfer_params does not name the sender"
    if not _number(message.get("remote_port"), 2**16) or message.get("tp_size") != 1:
        return "kv_transfer_params does not name the port of a sender with one GPU"
    # Without this time, vLLM would also read blocks that the sender gave away long ago.
    if type(message.get("remote_blocks_expiry_time")) not in (int, float):
        return "kv_transfer_params does not say how long the sender keeps the blocks"
    return None


def refuse_transfer(request, role: str) -> None:
    params = request.sampling_params
    message = (params.extra_args or {}).get("kv_transfer_params")
    if message is None:
        return
    problem = None
    if not isinstance(message, dict):
        problem = "kv_transfer_params is no object"
    elif role == "kv_consumer":
        if message.get("do_remote_decode"):
            problem = "this vLLM only receives context"
        elif message.get("do_remote_prefill"):
            problem = message_problem(message)
    elif message.get("do_remote_prefill") or message.get("remote_block_ids"):
        problem = "this vLLM only sends context"
    elif message.get("do_remote_decode") and params.max_tokens != 1:
        problem = "a request whose context goes to another vLLM needs max_tokens 1"
    if problem:
        raise VLLMValidationError(problem, parameter="kv_transfer_params")


def refuse_request(request, transfer=None) -> None:
    """Works for a request of the web server and for one of the scheduler. `transfer` is vLLM's --kv-transfer-config."""
    refuse_user(request.cache_salt)
    if request.mm_features or request.prompt_embeds is not None or request.lora_request is not None:
        raise VLLMValidationError("NoTattle supports only text")
    if request.sampling_params is None:
        raise VLLMValidationError("NoTattle supports only text generation")
    if request.resumable:
        raise VLLMValidationError("NoTattle does not support a prompt that comes in parts")
    if transfer is not None:
        refuse_transfer(request, transfer.kv_role)


def _ours(scheduler) -> bool:
    if isinstance(scheduler, str):
        return scheduler == SCHEDULER
    return getattr(scheduler, "__module__", "").startswith("notattle_vllm")


def check_each_request() -> None:
    """An error in vLLM's scheduler stops the whole server. So the process that talks to the clients checks first."""
    start, process, generate = InputProcessor.__init__, InputProcessor.process_inputs, AsyncLLM.generate

    def checked_start(self, vllm_config, *args, **kwargs):
        self.notattle = _ours(vllm_config.scheduler_config.scheduler_cls)
        if self.notattle:
            refuse_arguments(vllm_config)
            # A wrong path stops vLLM here, before it loads the model.
            public_text()
        else:
            logger.warning("NoTattle %s is installed but off. The missing argument is: --scheduler-cls %s", __version__, SCHEDULER)
        start(self, vllm_config, *args, **kwargs)

    def checked_process(self, *args, **kwargs):
        request = process(self, *args, **kwargs)
        if self.notattle:
            refuse_request(request, self.vllm_config.kv_transfer_config)
        return request

    # The web server begins a stream with status 200, and only then reads the first answer. An error at that
    # point is too late for the status. So the ID is also checked here, before the server begins a stream.
    def checked_generate(self, prompt, *args, **kwargs):
        if self.input_processor.notattle and isinstance(prompt, dict):
            refuse_user(prompt.get("cache_salt"))
        return generate(self, prompt, *args, **kwargs)

    InputProcessor.__init__, InputProcessor.process_inputs = checked_start, checked_process
    AsyncLLM.generate = checked_generate
