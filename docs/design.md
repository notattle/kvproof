# How NoTattle works

## The threats and the rules

Each row is a way in which data can reach the wrong user, and what the code does about it. The build proves every row for all inputs, and not only for the ones that somebody thought of testing.

| What can go wrong | What NoTattle does | Rule |
|---|---|---|
| A request runs as the wrong user | The user comes only from the key in this request, and the whole key has to match. The server keeps no user from an earlier request. | Right user |
| A user finds another user's context | Each saved context has an owner. A lookup compares the owner. | Isolation |
| Two different texts are taken for the same one | A lookup compares every token of the text, and not a hash (a short number computed from it). | Exact match |
| Two saved contexts end up in the same memory | A block of memory never belongs to more than one entry. | No sharing |
| Bytes of an earlier user are left in memory | A deleted block is overwritten with zeros before it is used again. The working memory holds exactly the loaded context and nothing older. | Scrubbing, Exact data, Clean start |
| A prompt is too long, and the engine answers anyway | The server refuses the prompt. It never cuts it, and the model does not run. | Clear refusals, Right answer |
| A response has parts of another response | The response is made only from this request and from what the engine wrote for it. | Right answer |
| A user makes a context public | No request can do that. Only the operator can, when the server starts. | No public saves |
| Memory goes to a new request while an old one still uses it | The block manager gives a block away only if no request and no running work holds it. A cancel does not free a block that work still writes. | No early reuse |
| A late message about old work changes new work | Each request and each piece of work gets a number that is never used again. A message with an old number changes nothing. | Late messages |
| The reuse count tells a user what others wrote | How much is reused depends only on the prompt and on entries that this user may read. | No influence |

This works in three steps:

1. Each rule is written next to the function that has to keep it, as a promise about every possible input.
2. The build checks a proof of each promise. The checker does not run examples. It follows the logic of the code.
3. If a proof does not fit the code, there is no program. So a later change to the code cannot break a proved rule by accident. Somebody would have to change the rule itself, and that is visible in the source.

To see whether this works, we planted 28 bugs, most of them of these kinds. Eight of them are our own versions of real bugs in vLLM and SGLang. The build refused all 28. The ordinary tests missed the two that compare hashes. The tests did not run yet on the current versions of bugs 22 and 28.

The proof covers the decisions of our program on one CPU. It does not make the hardware, the operating system or the proof checker correct, and a promise is only as good as its wording. [What is proved, and what is not](proofs.md) has the exact rules.

## The crates

There are five crates (packages of code) with the parts, and small programs that use them:

| Crate | What it does | What the build proves |
|---|---|---|
| `kvproof`, in `cache/` | The cache | Every contract in [proofs.md](proofs.md) |
| `engine` | Finds saved context for a prompt, has the model read the rest, and saves the result | Every contract in [proofs.md](proofs.md) |
| `server` | Turns the bytes of a request into the bytes of a response: it finds the user, reads the request, and has the engine answer it | Every contract in [proofs.md](proofs.md) |
| `blocks` | The block manager. It decides which request may use which block of cache memory. | Every contract in [proofs.md](proofs.md) |
| `model` | A Llama model and its tokenizer, which turns text into numbers called tokens | Only that it is memory safe |

## The engine

A model reads a prompt one token at a time. What it remembers of the tokens is its context, here a list of bytes. If two prompts start alike, the engine can reuse the context of the part that they share, so the model does not read that part again.

| Function | What it does |
|---|---|
| `answer(user, prompt, limit, choice)` | Loads the longest start of the prompt that is saved for `user` or for the public, has the model read the rest, saves the prompt's context for `user`, and writes up to `limit` tokens. `choice` has the temperature, `top_p` and the seed. |
| `begin(user, prompt)` and `one_more(choice)` | The two halves of `answer`. The server uses them, so that it can send each token when it is there. |
| `save_public(tokens)` | Saves a context that everybody can reuse. It is for the operator, and starts from an empty context. |
| `forget(user, prompt)` | Deletes what `user` saved for exactly this prompt. |

One block of the cache holds one whole context. If the cache is full or the context is too long, `answer` still answers and saves nothing. It also saves nothing if it reused a context for the whole prompt, because that context is already there.

## The cache

`Cache::new` allocates a fixed number of blocks, all of the same size, and no other function adds a block. Each entry has an owner (one user, or the public), a list of tokens (`u32` numbers), and data (bytes). The data goes into one block that no other entry uses.

| Function | What it does |
|---|---|
| `Cache::new(blocks, block_size)` | Makes an empty cache. |
| `insert(user, tokens, bytes)` | Saves an entry that only `user` can read. It returns `Stored`, `Full` or `TooLong`. |
| `insert_public(tokens, bytes)` | Saves an entry that everybody can read. It returns the same three answers. |
| `lookup(user, tokens)` | Returns the data of the oldest entry with these tokens that `user` may read, or nothing. |
| `delete(user, tokens)` | Deletes every private entry of `user` with these tokens, and says whether there was one. |
| `delete_public(tokens)` | Does the same for public entries. It is for the operator of the cache. |

A delete writes zeros over the block and puts it on a list of free blocks. The next insert takes a block from that list.

## The block manager

Engines such as vLLM cut the cache memory into blocks. Each block holds what the model remembers of a fixed number of tokens, and requests that start alike share blocks. The block manager never touches this memory. The engine tells it what happens, and it answers with block numbers.

The engine sends these messages, one after the other. Work is a step of the model or a transfer: anything that reads or writes blocks for some time.

| Message | What the manager does |
|---|---|
| A request starts, with its user, its tokens and how many of them are public | It gives the request a number and the filled blocks that it can reuse. |
| A request needs more blocks | It gives idle blocks, or says that it is full. An idle block is one that no request and no work holds. If it still has text from earlier, that text is forgotten, and the oldest goes first. |
| A request has more tokens | It adds them to the text of the request. |
| Work starts, up to some token | It gives the work a number. The work now holds all blocks of the request. |
| Work ends, well or not | If it went well, the blocks that it completed can now be found. If not, the request can start no more work, and nothing of it can be found. |
| A request ends or is cancelled | The request lets go of its blocks. Work that still runs keeps them until it ends. |
| Forget all idle blocks, look up a text, or count the idle blocks | It does that. |

`plug` is a small program that reads these messages from a pipe and writes the answers. `vllm_plugin/notattle_vllm.py` connects vLLM 0.36.0 to it with vLLM's own option for a different scheduler, so none of vLLM's files change:

```python
LLM(model, scheduler_cls=NoTattleScheduler, block_size=32, async_scheduling=False)
```

vLLM cannot use a block that our manager did not give it, for two reasons. vLLM's own block pool is never created, so there is no other place to get a block from. And before each step, the adapter compares the blocks that vLLM is about to use with the manager's answers, and stops with an error if they differ.

The user is the request's `cache_salt`, and a request without one is refused. The adapter also refuses to start with, or refuses a request that has: a KV connector (transfers between machines), speculative decoding, LoRA, async scheduling, pipeline or data parallelism, cache events, images or other media, prompt embeddings, and models with anything but one kind of full attention.
