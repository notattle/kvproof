# Changes

Each version of the package works with exactly one version of vLLM.

## 0.1.2

For vLLM 0.36.0. Only the text changed: the quick start on the package page makes the file that it uses, and says what to do without a GPU.

## 0.1.1

For vLLM 0.36.0. The first version on PyPI (0.1.0 was only on TestPyPI):

- A proved block manager for vLLM, with one argument for `vllm serve`
- Saved context that only its own user can reuse, and public text that all users can reuse
- Two vLLM processes that share the work, over NIXL 1.5.2 (the optional extra `transfer`)
