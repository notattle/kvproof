# Changes

Each version of the package works with exactly one version of vLLM.

## Not released yet

- One main promise now covers every sequence of events: work reads only context of its own user or of the operator's public text. The block manager keeps it for every input, and this is proved. Before, each rule was proved for one call at a time.
- The main promise also covers context that came from another vLLM process. After each copy, the receiver asks the sender whether it still holds the blocks, and uses them only after a yes. The sender says yes at most once. Before, a receiver could use blocks that the sender gave away during the copy if the two clocks were wrong, or if two receivers got the same message.
- Both vLLM processes need this version. They ask over the port that vLLM already uses for its first contact, so you open no new port.
- Both processes need the same size of blocks.
- A transfer between two vLLM processes starts only with a message that the receiver's manager accepted for the same request. Before, the part in Python made sure of that, without a proof.

## 0.1.3

For vLLM 0.36.0:

- The block manager now makes sure that a receiver uses each message of a sender only once, and this is proved. Before, a part in Python did it, with a clock and no proof.
- If you use two vLLM processes, update the sender first. A receiver with this version answers a message of an older sender with the status 400. An older receiver still takes the messages of a new sender.

## 0.1.2

For vLLM 0.36.0. Only the text changed: the quick start on the package page makes the file that it uses, and says what to do without a GPU.

## 0.1.1

For vLLM 0.36.0. The first version on PyPI (0.1.0 was only on TestPyPI):

- A proved block manager for vLLM, with one argument for `vllm serve`
- Saved context that only its own user can reuse, and public text that all users can reuse
- Two vLLM processes that share the work, over NIXL 1.5.2 (the optional extra `transfer`)
