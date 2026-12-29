# Structure and names

These are the rules for where things go and what they are called. If a rule makes a change worse, say so in the pull request, and change the rule in the same pull request. Do not make a silent exception.

## The main idea

Proved code and code that is only tested never share a crate (a package of code). A reader has to see from the folder what a claim covers.

- A proved crate makes decisions. It gets bytes and values, returns bytes and values, and never opens a file, a socket or a pipe.
- A program is a thin shell around proved crates. It does the input and output, and it is as small as possible, because nothing proves it. If a program has to decide something about users, memory or requests, move that decision into a proved crate.

`server/` and `serve/` show the pattern: `server` turns the bytes of a request into the bytes of a response, and `serve` only moves those bytes over the network. `blocks/` and `plug/` are the same.

## Folders

The repository is flat. Each crate is one folder at the top, and no crate is inside another.

| Kind | Folders | Rule |
|---|---|---|
| Proved libraries | `cache`, `blocks`, `engine`, `server` | Has contracts, proofs, tests and planted bugs |
| Library that is only memory safe | `model` | Math goes here. No rule about users can depend on it being right. |
| Programs | `serve`, `chat`, `plug` | People or other programs run them |
| Demos and comparisons | `demo`, `story`, `compare` | They show or measure something, and `verify.sh` runs them |
| Data for tests | `reference` | Files with the script that made them |
| Code for other projects | `vllm_plugin` | One folder for each project, with the name `PROJECT_plugin` |
| Planted bugs | `bugs` | Only patches |
| Documents | `docs` | One page for each question that a reader has |

Do not add folders such as `utils`, `common`, `helpers`, `misc` or `scripts`. They have no topic, so everything ends up in them. If two crates need the same function, put it in the lower one, or make a crate with a real topic.

Crates depend on each other in one direction only: `cache` and `model`, then `engine`, then `server`, then the programs. `blocks` stands alone. A lower crate never knows about a higher one.

## Files in a crate

```
blocks/
  BUILD.bazel              one library or program, and its tests
  src/lib.rt               the public types, functions and contracts
  src/read.rt              one more topic
  src/tests.rt             the ordinary tests
  specs/Lib.antt           the definitions that the contracts use
  proofs/Lib.antt          one answer for each goal
  proofs/Lemmas.antt       general facts that the answers use
  proofs/Invariants.antt   loop invariants
```

- `src/lib.rt` starts with a `//!` comment: one sentence that says what the crate does, and then what its promises cover. All contracts that users of the crate rely on are in this file, so that a person can review them in one place.
- `src/main.rt` of a program has only the comment, the usage line and a call. The work is in a second file with the name of its topic, such as `net.rt` or `pipe.rt`.
- `specs/Lib.antt` is the file that people have to read and trust. Keep it short, and give each definition a comment in plain words. No proof goes there.
- `proofs/` is for the machine. A person does not have to read it to trust the result.
- Leave out files that would be empty. A program without proofs has no `proofs/` folder.

## When to split a file

Split by topic, and not by length. A new file is right if you can name it with one ordinary word and describe it in one sentence without "and".

- Split if a part has its own input and its own tests, as `read.rt` does for reading messages.
- Split if a file is longer than about 500 lines and has a second topic. If it has only one topic, leave it whole.
- Keep a type and the functions that keep its invariants in one file, also if the file gets long. `blocks/src/lib.rt` is an example.
- Do not split one long function over several files, and do not make a file for a single short helper.
- Tests stay in one `tests.rt`. A model for tests, such as `blocks/src/slow.rt`, gets its own file, because it must not share code with the crate.

## When to make a new crate

Make one if the part has its own promises that somebody can state without the rest, or if proved and unproved code would mix. Otherwise add a file. For a new crate:

1. Add the folder with `BUILD.bazel` and `src/`. `verify.sh` finds each crate by its `BUILD.bazel` and searches it for forbidden words.
2. If it is proved, add it to the tests in step 5 of `verify.sh`, to the list of names in `plant`, and as a part `bugs-NAME` in `verify.sh` and in the GitHub workflow.
3. If it is a program, add it to the verdicts in step 3 of `verify.sh`.
4. Add it to the tables in [the design](design.md#the-crates), in this page and in [the development guide](development.md).
5. If it is proved, add its rules to [the claims](proofs.md), and at least one planted bug for each kind of rule.

## Names

Use ordinary English words, and say what a thing is or does. A new reader must be able to guess the meaning.

| Thing | Rule | Example |
|---|---|---|
| Crate | One noun for a library. A program can be a verb. | `engine`, `serve` |
| Source file | One lowercase word for the topic | `keys.rt`, `read.rt` |
| Type | A noun, or a past participle for a result | `Manager`, `Started` |
| Function | A verb, or a noun for what it returns | `grow`, `idle` |
| Clause of a contract | One or two words for the promise | `right`, `no_influence` |
| Test | A whole sentence that is true | `another_user_finds_nothing` |
| Lemma | What it shows, in one or two words | `made_kept` |
| Planted bug | Number, then what goes wrong as a sentence | `25_late_done_ends_newer_work.patch` |
| Document | One or two lowercase words with a hyphen | `planted-bugs.md` |
| Skill | Verb and object | `write-a-proof` |

- Do not shorten words: `request` and not `req`. Units and terms that everybody in the field uses, such as `KV`, are fine.
- One thing has one name everywhere. A `user` is never also a `tenant` or a `client`, and a `block` is never also a `page`.
- In examples, the users are Ana and Ben. Keys in examples start with `fake-key-`.
- Planted bugs keep their numbers. A new one gets the next number, also if an old one is removed.
- There is one exception: the crate in `cache/` has the name `kvproof`, because it was a project of its own first.

## Comments

- A comment says why, or states a fact that the code cannot show. It does not repeat the code.
- Each public function has a comment of one or two sentences above its contract.
- Do not leave dead code, or a `TODO` without the number of an issue.

## Documents

- `README.md` is for somebody who sees the project for the first time. Keep it under 800 words, and link to `docs/` for the rest.
- Each fact has one home, and other pages link to it. Claims are only in `proofs.md`, plans only in `roadmap.md`, and commands only in `development.md`.
- History belongs in the commit messages. A page says how things are now, and not what changed.
- `AGENTS.md` has the short rules for coding agents and links here. A skill is a list of steps for one task. If a skill explains background, move that part to `docs/`.

## Dependencies, tools and data

- Prefer no dependency. Ask in an issue before you add one, and give its version and its checksum.
- There is one script for the verification, `verify.sh`. Add a step to it instead of a second script.
- Do not commit models, wheels, keys, build output or files that a command can make again. `reference/` is the exception, because it is evidence from another program.

## Commits and pull requests

- A commit title is one sentence that starts with a verb and says what the project can do now. The text says why, and what is not done.
- Code, its proof, its tests, its planted bug and its claim go in the same pull request.
- A change that only moves or renames things does not change behavior too.
