"""Turns the operator's system prompt into the tokens with which a chat begins.

This part has no proof, and it needs none to keep users apart: the manager compares the tokens of each
request with these, and shares only a start that is equal.
"""

import os

VARIABLE = "NOTATTLE_PUBLIC"


def public_text() -> str | None:
    path = os.environ.get(VARIABLE)
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as file:
            # Most editors end a file with a line break that is not in the prompt.
            text = file.read().removesuffix("\n")
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"NoTattle cannot read the file in {VARIABLE}: {error}") from error
    if not text:
        raise ValueError(f"The file in {VARIABLE} is empty: {path}")
    return text


def public_tokens(model_config) -> list[int]:
    text = public_text()
    if text is None:
        return []
    from vllm.renderers.hf import safe_apply_chat_template
    from vllm.tokenizers import cached_tokenizer_from_config

    def chat(message: str) -> list[int]:
        messages = [{"role": "system", "content": text}, {"role": "user", "content": message}]
        return list(safe_apply_chat_template(
            model_config, tokenizer, messages, tokenize=True, add_generation_prompt=True, return_dict=False
        ))

    try:
        tokenizer = cached_tokenizer_from_config(model_config)
        one, other = chat("one"), chat("2")
    except Exception as error:
        raise ValueError(f"NoTattle cannot use {VARIABLE} with this model's chat template: {error}") from error
    # The start that does not depend on the user's message.
    return one[: next((i for i, (a, b) in enumerate(zip(one, other)) if a != b), 0)]
