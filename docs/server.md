# The server

## With Docker

First build the image, as in [the development guide](development.md#set-up-a-new-laptop). This command builds the server with its proofs, makes a key file with a fake key and starts the server:

```sh
docker run --rm -it -p 127.0.0.1:8000:8000 -v notattle-build:/root/.cache notattle bash -c '
  bazel build //serve && echo "1 fake-key-for-ana-0001" > /tmp/keys &&
  bazel-bin/serve/serve /opt/smol /tmp/keys --address 0.0.0.0:8000'
```

When it prints `Listening on 0.0.0.0:8000`, send the request below from another terminal. Because of `-p 127.0.0.1:8000:8000`, only programs on your computer can reach it.

To chat in the terminal instead:

```sh
docker run --rm -it -v notattle-build:/root/.cache notattle bash -c 'bazel build //chat && bazel-bin/chat/chat /opt/smol'
```

## The program

First build it, as in [the development guide](development.md). The program is then `bazel-bin/serve/serve` in the build container, and it runs on Linux with an x86-64 processor. It needs a folder with the files `model.safetensors`, `tokenizer.json` and `config.json` of the model. The [`Dockerfile`](../Dockerfile) has their addresses and checksums.

The key file has one line for each key: a user number, a space, and a key of at least 16 characters. These two keys are fake:

```
1 fake-key-for-ana-0001
2 fake-key-for-ben-0002
```

```sh
bazel-bin/serve/serve MODEL_FOLDER KEY_FILE
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer fake-key-for-ana-0001" \
  -d '{"messages":[{"role":"user","content":"What is the capital of France?"}],"temperature":0}'
```

The server listens on `127.0.0.1:8000`, so only programs on the same machine can reach it. `--address ADDRESS` changes that. The server has no encryption. If other machines have to reach it, put it behind a proxy that has encryption, because otherwise anybody on the network can read the keys and the chats.

With `--share-system-text`, the operator saves the context of the model's usual system text as public before the first request. Every user can then reuse it. No request can save a public context.

| Request | Answer |
|---|---|
| `POST /v1/chat/completions` | The model's answer, in the format of the OpenAI chat API. With `"stream": true` it comes in parts. |
| `GET /v1/models` | The name of the one model |
| `GET /health` | `{"status":"ok"}` |

The body can have `messages`, `max_tokens`, `temperature`, `top_p`, `seed`, `stream`, `model` and `user`. Any other field gets an error, and so does a field that is there twice.

- A message has a `role` (`system`, `user` or `assistant`) and a `content`, which is text.
- `temperature` is from 0 to 2, and 1 if it is not there. `top_p` is above 0 and at most 1, and 1 if it is not there. The server ignores digits after the third decimal.
- `seed` is 0 if it is not there. So the same request always gets the same text, also at temperature 1.
- `max_tokens` is 256 if it is not there, or less if the context has less room.
- `user` has no effect. Only the key says who the user is.

A request can have at most 65,536 bytes, and a client has 10 seconds to send it. The prompt and the answer together can have at most 1,024 tokens. The server refuses a request that does not fit, and never cuts it. It answers one request at a time and closes the connection after each one. The cache holds 32 contexts. When it is full, the server still answers but saves nothing more, because it cannot remove old entries yet.

The server prints one line for each request, with the user number and counts of tokens. It never prints a key or the text of a chat.
