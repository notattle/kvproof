"""Says what NoTattle cannot do: for the arguments of vLLM at the start, and for each request."""

from vllm.exceptions import VLLMValidationError
from vllm.v1.engine.async_llm import AsyncLLM
from vllm.v1.engine.input_processor import InputProcessor

from notattle_vllm import SCHEDULER, __version__, logger
from notattle_vllm.public import public_text


def refuse_arguments(config) -> None:
    parallel, scheduler = config.parallel_config, config.scheduler_config
    found = [
        name
        for name, used in {
            "more than 2 steps at once (--async-scheduling-depth)": scheduler.async_scheduling and scheduler.async_scheduling_depth > 2,
            "a KV connector": config.kv_transfer_config is not None,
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


def refuse_request(request) -> None:
    """Works for a request of the web server and for one of the scheduler."""
    refuse_user(request.cache_salt)
    if request.mm_features or request.prompt_embeds is not None or request.lora_request is not None:
        raise VLLMValidationError("NoTattle supports only text")
    if request.sampling_params is None:
        raise VLLMValidationError("NoTattle supports only text generation")
    if request.resumable:
        raise VLLMValidationError("NoTattle does not support a prompt that comes in parts")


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
            refuse_request(request)
        return request

    # The web server begins a stream with status 200, and only then reads the first answer. An error at that
    # point is too late for the status. So the ID is also checked here, before the server begins a stream.
    def checked_generate(self, prompt, *args, **kwargs):
        if self.input_processor.notattle and isinstance(prompt, dict):
            refuse_user(prompt.get("cache_salt"))
        return generate(self, prompt, *args, **kwargs)

    InputProcessor.__init__, InputProcessor.process_inputs = checked_start, checked_process
    AsyncLLM.generate = checked_generate
