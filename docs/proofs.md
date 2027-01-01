# What is proved, and what is not

The main promise of NoTattle is:

> Work reads only saved context of its own user, or of the operator's public text. This is true after any sequence of events, in any order and of any length. It is also true for context that came from another vLLM process.

"Work" is a step of the model or a transfer, so anything that reads or writes cache memory for some time. The events are all that can happen to the block manager: requests that start, grow, stop or get cancelled, work that ends well or fails, late messages, transfers, and the wish to forget everything. With [two vLLM processes](vllm.md#two-vllm-processes-that-share-the-work), each has its own block manager, and the promise covers any number of them together. It is proved for the block managers, and it holds if vLLM does [what we trust it for](#what-the-main-promise-trusts-vllm-for). vLLM itself is not proved.

The block manager is proved in Rattle. The code around it is tested, and vLLM is trusted. This page says exactly where each line is.

| Part | Language | How we know that it works |
|---|---|---|
| The block manager: who may reuse which block, and when a block is free | Rattle | [Proved](#the-main-promise) for every input |
| The reader of the messages | Rattle | Proved that it never panics or runs forever, and that it changes the manager only by events that the main promise covers. [Tested](#what-is-only-tested) for the rest |
| The program `plug`, which connects the manager to vLLM | Rattle | [Tested](#what-is-only-tested) |
| The adapter for vLLM | Python | [Tested](#what-is-only-tested) |
| vLLM, the model, the hardware | | [Trusted](#what-we-trust) |

- [The threats](#the-threats)
- [How to read a contract](#how-to-read-a-contract)
- [The main promise](#the-main-promise)
- [What else is proved](#what-else-is-proved)
- [Real bugs in vLLM, and what covers them](#real-bugs-in-vllm-and-what-covers-them)
- [What is only tested](#what-is-only-tested)
- [What we trust](#what-we-trust)
- [What is not covered](#what-is-not-covered)

## The threats

Each row is a way in which data can reach the wrong user, and what the code does about it. The build proves every row for all inputs, and not only for the ones that somebody thought of testing.

| What can go wrong | What NoTattle does | Rule |
|---|---|---|
| A request gets another user's saved context | A private block belongs to one user. A search compares the user. | The main promise |
| Two different texts are taken for the same one | A search compares every token of the text, and not a hash (a short number computed from it). | Right content |
| A request makes a context public | No request can do that. Only the operator can, when vLLM starts. | Only the operator's text |
| Memory goes to a new request while an old one still uses it | The block manager gives a block away only if no request and no running work holds it. A cancel does not free a block that work still writes. | The main promise |
| A late message about old work changes new work | Each request and each piece of work gets a number that is never used again. A message with an old number changes nothing. | Late messages |
| Saved context comes from another vLLM process, but it belongs to another user or another text | The sender gives the user and the tokens of the context along. The receiver compares both with the request, and every token. | The main promise |
| The sender gives a block to another user while the receiver still copies it | After the copy, the receiver asks the sender. The sender's manager says yes only if it held the blocks until now, and only once. Without a yes, nobody reads the copy, and the request reads its prompt again. | The main promise |
| Two answers read the same saved context from another process. The sender frees it after the first read, so the second one can read what another user wrote there | The sender says yes only once. A receiver also refuses the second use of a message before it copies anything. That answer reads the prompt again. | The main promise, and only once |
| A request reuses a block that is not filled yet, or waits because of another user | A request with the same beginning as a running one waits for it. It only waits for a request of its own user or for public text, and no longer than that request runs and is not broken. | Right wait |

## How to read a contract

In Rattle, a promise stands next to the function that keeps it, and the build demands a proof. This one decides whether a user may read a block:

```rattle
fn can_use(user: &[u8], block: &Block) -> bool
    ensures { result ≡ true ↔ specs.CanUse user.now block.now }
{
    block.public || block.user.as_slice() == user
}
```

`CanUse` is the definition that a person has to read and agree with: the block is public, or it was given to this user. The `ensures` line says that the function answers `true` exactly in this case. If somebody forgets to compare the user, there is no proof, and so there is no program. [One of the planted bugs](planted-bugs.md#real-bugs-as-planted-bugs) makes this mistake in the lookup.

Larger promises are built from such small ones.

## The main promise

The block manager never touches the memory itself. The engine (vLLM with our adapter) tells it what happens, and it answers with block numbers. A rule about block numbers alone does not say what work reads. So the end of [`blocks/specs/Lib.antt`](../blocks/specs/Lib.antt) also describes the real memory: for each place of each block, whose context is there and from which tokens, and which request wrote it. The code never sees this description. It exists only for the proof.

The description has five parts:

| Part | Name | In plain words |
|---|---|---|
| The events | `Event`, `Does` | The 13 things that can happen to a manager, and what each one changes. For example, a request gets only blocks that nobody used. |
| The memory | `World`, `effect`, `written`, `copied_to` | What is in the memory of one process. Running work can write at any time between two events. At the start, the memory can hold anything. |
| What work may read | `MayRead` | A block that its request reused, a place that its own steps computed, or a place from a transfer that got the sender's yes. Nobody may read a copy before that. |
| The facts that we trust | `MayWrite`, `MayCopy`, `MayAsk`, `Trusted` | What vLLM, NIXL and the network have to do. They are listed below. |
| Any sequence | `Reachable` | Any number of processes, each with a manager and a memory, after any number of events, writes, copies, questions and answers, in any order. |

A transfer between two processes has these steps:

1. The sender's manager gives blocks away under a number. The sender's message says for whom they are, which tokens they have, and how many of them are for everybody.
2. The receiver's manager accepts the message for a request of the same user with the same tokens. Then the copy can start.
3. NIXL copies the blocks. In the description, it can do that at any time, also after the sender freed them and gave them to somebody else. So the copy can have anything in it.
4. The receiver asks the sender by this number. The sender's manager says yes only if the transfer still runs there, and the same step ends it. So nobody gets a second yes.
5. Only with this yes, the receiver's manager counts the transfer as good.

Messages can be late, lost or repeated, and they can go to several receivers. If the yes gets lost, the transfer failed. No clock decides any of this.

Two promises follow, and [`blocks/proofs/System.antt`](../blocks/proofs/System.antt) proves them:

- `OnlyAllowed`: each place that running work can read has context of the user of that work, or context whose tokens are the start of an operator's public text. If a place came from another process, this is the public text of the process that computed it. A request that was cancelled is no exception, as long as its work runs.
- `OnlyOnce`: no two transfers of one receiver used the same message. A message is known by the name of its sender and a number.

A promise about events is worth nothing if the code can do something else. So each function that changes a manager promises in `happens` which event it was. Programs can only call `manager`, which makes a new manager, and `answer`, which handles messages. `answer` promises in `steps` that nothing but these events happened, whatever the bytes are. If somebody adds a function that does something else, and a message calls it, the build refuses it. All other functions of a manager are private, and `verify.sh` makes sure that no other function of `blocks` becomes public.

### What the main promise trusts vLLM for

For each process:

- A step writes only the tokens that it was planned for, and only into the blocks of its request (`MayWrite`). vLLM computes the last token of a prompt again after a transfer, and nobody reads the copy of it before.
- Work reads only the places in `MayRead`.
- If vLLM says that a step went well, this step computed all its tokens (`Trusted`).
- What a step computes for a token comes from the text of this request up to this token (`written`).
- vLLM gives each request the right user and the right tokens, and the operator's text is the operator's.

For two processes, this also trusts NIXL and the network:

- A copy takes only the blocks that the message names, from the process that the message names, and puts each one at the same place of the receiver's blocks. It ends before the receiver asks, and then everything is there (`MayCopy`, `MayAsk`).
- The message reaches the receiver as the sender made it (`Trusted` for `accepts`).
- The answer to a question comes from the process that was asked, and reaches the transfer that asked. The network can lose it, and it can bring it late (`answer` in `Reachable`).
- No two processes have the same random name (`Unique`).

None of these is proved. [What we trust](#what-we-trust) has the rest, such as the hardware.

## What else is proved

The contracts are the `ensures` lines in [`blocks/src/lib.rt`](../blocks/src/lib.rt). An invariant is a fact that every function has to keep true, and the invariants are the `ghost` lines of `Manager` in the same file. The main promise does not say that an answer is right, that saved context is ever reused, or that a request waits for a good reason. These promises do:

| Rule | In plain words | Where |
|---|---|---|
| Right content | A request is only told to reuse a block that was reported as filled, for the same user or for everybody, with exactly the same tokens from the start of the text. The manager compares the tokens and not a hash. | `right` on `look` and `find`, `happens` on `start`, invariant `ok` |
| One writer | While work writes a block, nobody can find that block, and only the request of that work holds it. | invariant `one_writer` |
| Only the operator's text | A filled block for everybody holds exactly the start of the text that the operator gave at the beginning. A block of a request is for everybody only if the request's text, from its start to the end of this block, is also in the operator's text. No event changes the operator's text. | invariant `only_operator`, `right` and `longest` on `public_blocks`, `happens` on `start` |
| Same user | All requests and all work that hold a private block belong to one user. | invariant `same_user` |
| Right wait | The manager says "wait" only if a running request that isn't broken holds an unfilled block at this place, with exactly the same tokens from the start of the text, and belongs to the same user or has a public block there. If there is such a request, it says "wait". So for the same place in the text, the private requests of other users can't change whether a request waits. | `right` and `useful` on `wait`, `no_influence` in [`blocks/proofs/Reads.antt`](../blocks/proofs/Reads.antt) |
| No wait for lost work | A request that stopped is gone from the list, and one whose work failed is broken. So from the next question on, nobody waits for it. | `happens` on `stop`, `gives_up` on `finish`, `right` on `wait` |
| Late messages | A message with an old, unknown or repeated number changes nothing. No number is used twice. | `late` on `grow`, `text`, `begin`, `end`, `confirm`, `stop` and `discard`, `unchanged` on `start`, `grow`, `begin`, `send`, `accept`, `receive` and `arrive` |
| No message is lost for a wrong request | A message that the manager refused for another user or another text is not used up. | `right` and `unchanged` on `accept` |
| Usefulness | "Full" is only said if fewer blocks are idle than the engine asked for. If a matching filled block is there, it is found. Work that goes well, in order, makes its blocks findable. | `full` and `count` on `grow`, `longest` on `start` and `look`, `useful` on `find`, `accept` and `finish` |
| Safe reading | No bytes can make the reader of the messages panic or run forever. | `#![total]` in [`blocks/src/lib.rt`](../blocks/src/lib.rt) |

Before a transfer starts, it needs two answers of the receiver's manager. First `accept` says yes to a message for this user and these tokens, and then `receive` starts the transfer. `receive` takes the yes away, so it cannot start a second one. If the request stops before its transfer, the adapter gives the message up (`discard`), and nobody can use it any more.

The manager knows a message by the name of its sender and a number. The name is random and new after each start of the sender, and the number is the one that the sender's manager gave to the transfer. The manager remembers up to 1,024 senders and 1,024 numbers of each, and needs no clock. If the numbers of a sender have no more room, the lowest one goes, and from then on everything up to it counts as used. So the manager sometimes refuses a message that nobody used (`useful` on `accept` says when), but never accepts one twice. It also refuses each message of a 1,025th sender, until the receiver starts again. After a refusal, the request reads its prompt itself.

One request can have several pieces of work at once, and the rules hold for any number of them. New work starts where the last planned work stops (`happens` on `begin`). Work completes blocks only if it starts where the finished work stops, no earlier work can still write there, and all tokens of its blocks are known. Work that ends in the wrong order, or before its tokens are known, completes nothing (`happens` on `finish`, invariants `ok` and `one_writer`). An engine needs this when it plans a step before the last one ended, as [vLLM does](vllm.md#two-steps-at-once).

The build proves that each function of the crate ends and never panics. That the reader changes a manager only by events is proved. That it turns the bytes into the right calls is only tested.

Two requests cannot wait for each other. A request that waits did not start yet, so it holds no blocks and is not in the manager's list, and `wait` only names requests in that list. That vLLM asks again at each step, and that a request which was told to wait really starts later, is only tested.

No function has a `requires` clause, which is a condition that the caller must meet first. So the proofs leave out no input.

## Real bugs in vLLM, and what covers them

In each of these, `cache_salt` did not keep users apart. Only the first one is covered by the proof. In the others, NoTattle refuses the request or the start of vLLM, and that is Python code without a proof.

| Bug in vLLM | What NoTattle does | How we know it |
|---|---|---|
| Two answers to one request read the same transfer, and the second one comes too late ([issue 67065](https://github.com/vllm-project/vllm/issues/67065), open in 0.36.0) | It uses only what the sender still held after the copy, and each message once | Proved (the main promise, and the rule "Only once"), and [tested with two processes](results.md#two-answers-to-one-request) |
| A request loses its salt after a tool call ([GHSA-935w-9g4m-p28p](https://github.com/vllm-project/vllm/security/advisories/GHSA-935w-9g4m-p28p)) | It refuses a request without a user | Tested with requests that have no user. We did not repeat this bug |
| A salt that is equal to the name of a LoRA adapter gives the same cache entry ([GHSA-rh6f-3x46-j33q](https://github.com/vllm-project/vllm/security/advisories/GHSA-rh6f-3x46-j33q)) | It refuses LoRA | Tested |
| A long text for an embedding model loses the salt ([pull request 47696](https://github.com/vllm-project/vllm/pull/47696) repaired it) | It accepts only requests that write text | Not tested |

If vLLM gives a request the wrong user, and not none, our manager cannot notice it.

## What is only tested

- The package for vLLM. The adapter is Python and has no proof. It also turns the operator's text into tokens with the model's chat template. [The results](results.md) come from a real web server and the real cache memory, on CPUs and on one kind of GPU.
- How the reader of the messages turns bytes into calls, and the program `plug`. In the tests, 100,000 random sequences with about 5 million messages go through the reader. They have cancels, failures, late messages and requests that have to wait. After each message, the answer has to be the one that a second, slow version of the rules gives. That version is in [`blocks/src/slow.rt`](../blocks/src/slow.rt), and shares no code with the manager. The tests also give 100,000 packages of random bytes to the reader.

## What we trust

The proof is only as good as the parts below. If one of them is wrong, a promise can fail even though the build passes.

- The contracts, the invariants, and the definitions in `blocks/specs/Lib.antt`. A person has to read them and agree that they say the right thing.
- That vLLM and our adapter tell the block manager the truth. This means that a step that is reported as ended has really ended, that a block that is reported as filled was really written from these tokens, that the user and the tokens of a request are right, and that the public text at the start is the operator's. It also means that the model reads and writes only the blocks that the request was given. The proof is about the manager's decisions. vLLM itself is not proved, and neither is our adapter.
- For [transfers between two processes](vllm.md#two-vllm-processes-that-share-the-work): the facts [in the list above](#what-the-main-promise-trusts-vllm-for), that your backend carries the sender's message unchanged, that our adapter asks the sender after each copy and tells the manager the true answer, that vLLM starts a transfer only if our adapter got a number for it from the manager, and that both sides use the same model. The adapter on both sides is Python without a proof, and so are vLLM and NIXL.
- Rattle's proof checker, its front end (the part that reads the source), and its models of the processor and of Linux. Rattle is a research preview. Its authors say that they know of bugs in the front end and expect more. Its [threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) has the list.
- The prebuilt compiler. It is an unofficial build from [rattle-school](https://github.com/rattle-school/rattle-toolchain), and Anthropic did not make it. The checksum shows that the file is the one that we chose. It does not show that the file matches Anthropic's source, and we did not rebuild it to find out.
- Bazel (the build tool) and the hardware.

Bazel's strictest isolation does not work in every container, so `.bazelrc` selects a weaker one, `processwrapper-sandbox`. This changes how build steps are kept apart. It does not skip a proof.

## What is not covered

- A wrong user ID. Whoever can send a request with a user's ID counts as that user. [What you have to do](vllm.md#what-you-have-to-do) says how to prevent that.
- What vLLM does with a block. The proof is about which block a request gets, and not about the data that vLLM reads, writes or sends back.
- Timing. A prompt whose context is saved gets an answer faster, so anybody can find out which starts are public. Anybody can also notice that others are busy, because all users share one machine. In [a test on a CPU and on a GPU](results.md#what-the-time-of-an-answer-tells), a user guessed both at least 90% of the time, but learned nothing about another user's private text. That is a measurement, and we have no proof about time.
- Old blocks that make room. When many requests of one user need memory, idle blocks of other users are forgotten. So a user who measures time can learn that others are busy, and can make their next answers slower. No data moves between them.
- Which block of a text a request waits for. That is the first one that it cannot find, and blocks that were forgotten to make room for others can change it.
- Wiping. The block manager never touches the memory. A request can only be told to reuse a block that was filled for its user or for everybody, but the old bytes of a block stay there until vLLM writes over them.
- Other ways to move saved context between machines. Only [one way](vllm.md#two-vllm-processes-that-share-the-work) works, and the package refuses the others.
- Who may read the network between a sender and a receiver. NIXL does not encrypt the saved context, and each process that can reach the sender's port can read its cache memory.
- What the model learned. If a secret was in its training text, it can write that secret for anybody. A secret in the operator's public text is public too.
- Other ways to read memory, such as a debugger, a crash dump, swap space or a flaw in the processor.
- Running out of memory or stack. The program then stops.
