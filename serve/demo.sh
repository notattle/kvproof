#!/bin/bash
# Starts the real server and talks to it with curl: demo.sh SERVER MODEL_FOLDER
# It exits with 0 only if every answer is the expected one.
set -euo pipefail
SERVER=$1 MODEL=$2 AT=http://127.0.0.1:8000
WORK=$(mktemp -d)
stop() { printf 'demo: FAILED: %s\n' "$*" >&2; cat "$WORK/log" >&2; exit 1; }
# New fake keys for each run. They are never printed.
new_key() { od -An -N16 -tx1 /dev/urandom | tr -d ' \n'; }
ANA=$(new_key) BEN=$(new_key)
printf '1 %s\n2 %s\n' "$ANA" "$BEN" >"$WORK/keys"

"$SERVER" "$MODEL" "$WORK/keys" >"$WORK/log" 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null || true; rm -rf "$WORK"' EXIT
for _ in $(seq 100); do grep -q Listening "$WORK/log" && break; sleep 0.2; done
grep Listening "$WORK/log" || stop "the server did not start"

# Prints what it reads, and passes it on.
show() { local all; all=$(cat); printf '%s\n' "$all" >&2; printf '%s' "$all"; }
post() { curl -sS --max-time 80 -H "Authorization: Bearer $1" -H 'Content-Type: application/json' --data-binary "$2" "${@:3}" $AT/v1/chat/completions; }
expect() { grep -qF -- "$2" <<<"$1" || stop "expected $2 in: $1"; }
Q1='{"role":"user","content":"What is the capital of France?"}'
A1='{"role":"assistant","content":"The capital of France is Paris."}'
Q2='{"role":"user","content":"And of Italy?"}'

echo "--- The plain pages"
expect "$(curl -sS $AT/health | show)" '"ok"'
expect "$(curl -sS $AT/v1/models | show)" smollm2-135m-instruct

echo "--- Ana asks"
expect "$(post "$ANA" "{\"messages\":[$Q1],\"temperature\":0,\"max_tokens\":20}" | show)" '"cached_tokens":0'
echo "--- Ana asks more, and reuses her own context"
R=$(post "$ANA" "{\"messages\":[$Q1,$A1,$Q2],\"temperature\":0,\"max_tokens\":20}" | show)
expect "$R" '"cached_tokens":37'
echo "--- Ben sends the same text, and reuses none of hers"
S=$(post "$BEN" "{\"messages\":[$Q1,$A1,$Q2],\"temperature\":0,\"max_tokens\":20}" | show)
expect "$S" '"cached_tokens":0'
[ "${R%%,\"usage\"*}" = "${S%%,\"usage\"*}" ] || stop "the cache changed the answer"
echo "--- Ben asks again as a stream. Each line has the time when it came."
post "$BEN" "{\"messages\":[$Q1,$A1,$Q2],\"temperature\":0,\"max_tokens\":20,\"stream\":true}" -N |
  while IFS= read -r line; do [ -z "$line" ] || printf '%s %s\n' "$(date +%S.%2N)" "$line"; done | tee "$WORK/stream" | cut -c1-230
expect "$(cat "$WORK/stream")" 'data: [DONE]'
[ "$(cut -c1-5 "$WORK/stream" | sort -u | wc -l)" -ge 4 ] || stop "the stream came all at once"

echo "--- Refusals, each with its status"
refuse() { # STATUS NAME CURL_ARGUMENTS
  local answer
  answer=$(curl -sS --max-time 30 -w ' -> %{http_code}' "${@:3}")
  echo "$2: ${answer//$'\n'/}"
  expect "$answer" "-> $1"
}
CHAT=$AT/v1/chat/completions BODY="{\"messages\":[$Q1]}"
long=$(printf 'word %.0s' $(seq 1100))
refuse 401 "no key" --data-binary "$BODY" $CHAT
refuse 401 "wrong key" -H "Authorization: Bearer $(new_key)" --data-binary "$BODY" $CHAT
refuse 401 "start of a key" -H "Authorization: Bearer ${ANA:0:31}" --data-binary "$BODY" $CHAT
refuse 401 "two keys" -H "Authorization: Bearer $ANA" -H "Authorization: Bearer $BEN" --data-binary "$BODY" $CHAT
refuse 400 "unknown field" -H "Authorization: Bearer $ANA" --data-binary "{\"messages\":[$Q1],\"tools\":[]}" $CHAT
refuse 400 "not JSON" -H "Authorization: Bearer $ANA" --data-binary 'hello' $CHAT
refuse 400 "unclear size" -H "Authorization: Bearer $ANA" -H 'Transfer-Encoding: chunked' --data-binary "$BODY" $CHAT
refuse 400 "too long for the context" -H "Authorization: Bearer $ANA" --data-binary "{\"messages\":[{\"role\":\"user\",\"content\":\"$long\"}]}" $CHAT
refuse 404 "unknown page" $AT/other
head -c 70000 /dev/zero | tr '\0' 'a' >"$WORK/large"
refuse 413 "too large" -H "Authorization: Bearer $ANA" --data-binary "@$WORK/large" $CHAT
[ "$(grep -c 'user ' "$WORK/log")" = 4 ] || stop "a refused request reached the model"
echo "The server's log shows only the four answered requests with a user, so no refusal reached the model."

echo "--- 20,000 damaged requests over the network, and a client that is too slow"
python3 - <<'PY' || stop "the damaged requests"
import random, socket, time
rng = random.Random(4)
body = b'{"messages":[{"role":"user","content":"hello \\u00e9"}],"max_tokens":5}'
good = b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer wrong-wrong-wrong-wrong\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)
def talk(request):
    with socket.create_connection(("127.0.0.1", 8000), timeout=30) as wire:
        try:
            wire.sendall(request)
            wire.shutdown(socket.SHUT_WR)
            answer = b""
            while part := wire.recv(65536):
                answer += part
            return answer
        except (ConnectionResetError, BrokenPipeError):
            return b"reset"
answers = {}
for _ in range(20000):
    request = bytearray(good)
    for _ in range(rng.randrange(1, 5)):
        at = rng.randrange(len(request))
        kind = rng.randrange(4)
        if kind == 0: request[at] = rng.randrange(256)
        elif kind == 1: del request[at:at + rng.randrange(1, 40)]
        elif kind == 2: request[at:at] = rng.randbytes(rng.randrange(1, 20))
        else: del request[at + 1:]
        request = request or bytearray(b"x")
    status = talk(bytes(request))[9:12].decode() or "none"
    answers[status] = answers.get(status, 0) + 1
print("statuses:", dict(sorted(answers.items())))
assert "200" not in answers and set(answers) <= {"400", "401", "404", "413"}, answers
with socket.create_connection(("127.0.0.1", 8000), timeout=30) as wire:
    start = time.time()
    wire.sendall(good[:60])
    answer = wire.recv(65536)
    waited = time.time() - start
print(f"the slow client got {answer[9:12].decode()} after {waited:.0f} s")
assert 9 < waited < 13
PY

echo "--- After all that, Ana's and Ben's contexts are as before"
for key in "$ANA" "$BEN"; do
  expect "$(post "$key" "{\"messages\":[$Q1,$A1,$Q2],\"temperature\":0,\"max_tokens\":1}" | show)" '"cached_tokens":59'
done
kill -0 $PID || stop "the server ended"
for key in "$ANA" "$BEN"; do if grep -q "$key" "$WORK/log"; then stop "the log has a key"; fi; done
if grep -qiE 'france|paris|italy' "$WORK/log"; then stop "the log has a prompt"; fi
echo "The server still runs. Its log has no key and no prompt. The lines with a user:"
grep 'user ' "$WORK/log"
