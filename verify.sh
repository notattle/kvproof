#!/bin/bash
# Proves, tests and attacks the cache, the engine and the block manager, and runs the model and vLLM. Run it only in a container, because it edits the files here while it plants bugs. The Dockerfile and modal_build.py do that.
# It exits with 0 only if every step below gives the expected result.
#
#     verify.sh          runs everything
#     verify.sh PART     runs steps 1 and 2 and one part: proofs, models, vllm, web, bugs-cache, bugs-engine, bugs-server or bugs-blocks
#     verify.sh docs     checks only the documents. It changes nothing and needs no container.
#     verify.sh wheel FOLDER   runs steps 1 and 2, and puts the package for vLLM in the folder
#     verify.sh library FOLDER   runs steps 1 and 2, checks Rattle's own library, and saves these results in the folder.
#                        If a later part finds the folder as /library, it does not check the library again. The parts
#                        proofs and all never use it, so they check everything from zero.
#     verify.sh page     runs the commands of docs/vllm.md, on a GPU if there is one. It needs no container, only the
#                        package in dist/. It makes a Python environment in the home folder.
set -euo pipefail
cd "$(dirname "$0")"

PART=${1:-all}
case $PART in all | docs | proofs | models | vllm | web | bugs-cache | bugs-engine | bugs-server | bugs-blocks | wheel | library | page) ;; *) echo "verify: no part $PART" >&2; exit 2 ;; esac
part() { [ "$PART" = all ] || [ "$PART" = "$1" ]; }

BAZEL_FLAGS=(--curses=no --show_progress_rate_limit=60)
# Bazel uses a saved result only if the program, its options and all its input files are exactly the same.
if [ -d /library ] && [ "$PART" != proofs ] && [ "$PART" != all ]; then BAZEL_FLAGS+=(--disk_cache=/library); fi
LOG=$(mktemp)
# The image has the files of the two models here.
MODEL=/opt/model
CHAT=/opt/smol
CRATE=//cache:kvproof
step() { printf '\n=== %s\n' "$*"; }
stop() { printf 'verify: FAILED: %s\n' "$*" >&2; exit 1; }
# The package for vLLM has the program from the proved build.
pack() { # FOLDER
  bazel build "${BAZEL_FLAGS[@]}" //plug && [ -x bazel-bin/plug/plug.verdict ] && python3 vllm_plugin/wheel.py bazel-bin/plug/plug "$1"
}
# Leaves out Bazel's progress lines.
quiet() { grep -vE '^(Analyzing|Loading|Computing|Starting|$)' "$1" || true; }

if part docs; then
step "0. The documents: links, and what they count"
python3 - <<'PYTHON' || stop "the documents"
import glob, os, re, sys

problems = []
pages = sorted(glob.glob("*.md") + glob.glob("docs/*.md") + glob.glob(".claude/skills/*/SKILL.md"))
text = {page: open(page, encoding="utf-8").read() for page in pages}


def anchors(page):
    # Lines in a code block that start with # are no headings.
    prose = re.sub(r"^ *```.*?^ *```", "", text[page], flags=re.M | re.S)
    return [re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.*)$", prose, re.M)]


for page in pages:
    for link in re.findall(r"\]\(([^)\s]+)\)", text[page]):
        if link.startswith("http"):
            continue
        path, _, heading = link.partition("#")
        target = os.path.normpath(os.path.join(os.path.dirname(page), path)) if path else page
        if not os.path.exists(target):
            problems.append(f"{page}: {link} does not exist")
        elif heading and target in text and heading not in anchors(target):
            problems.append(f"{page}: {link} has no such heading")
    if page.startswith("docs/") and page not in re.findall(r"docs/[a-z-]+\.md", text["README.md"]):
        problems.append(f"README.md does not link to {page}")

if len(text["README.md"].split()) > 800:
    problems.append("README.md has more than 800 words")
bugs = len(glob.glob("bugs/*.patch"))
for page in pages:
    for count in re.findall(r"plants?(?:ed)? (\d+) bugs|(\d+) planted bugs", text[page]):
        count = "".join(count)
        if int(count) != bugs:
            problems.append(f"{page} says {count} planted bugs, and bugs/ has {bugs}")
for crate in sorted(os.path.dirname(build) for build in glob.glob("*/BUILD.bazel")):
    if crate.startswith("bazel-"):
        continue
    for page in ("docs/structure.md",):
        if not re.search(rf"`{crate}[`/]", text[page]):
            problems.append(f"{page} does not name the crate {crate}")
print("\n".join(problems) or f"{len(pages)} pages: every link works, and the counts fit")
sys.exit(bool(problems))
PYTHON
fi
if [ "$PART" = docs ]; then echo "verify: the part docs gave the expected result"; exit; fi

if [ "$PART" = page ]; then
step "The commands of docs/vllm.md"
# A block of code on the page has a name after its language, such as: ```sh install
block() { awk -v name="$1" '$1 ~ /^```/ { if (on) exit; on = ($2 == name); next } on { sub(/^   /, ""); print }' docs/vllm.md; }
for name in environment cpu install text serve check result; do [ -n "$(block "$name")" ] || stop "the page has no block $name"; done
running() { pgrep -f '/notattle_vllm/plug [0-9]' >/dev/null; }
{ block environment; nvidia-smi -L >/dev/null 2>&1 || block cpu; block install; block text; } >"$LOG.setup"
set +u; . "$LOG.setup" || stop "the setup"; set -u
block check >check.py
block serve >"$LOG.serve"
setsid bash "$LOG.serve" >"$LOG" 2>&1 &
server=$!
trap 'kill -9 -- -$server 2>/dev/null || true' EXIT
for _ in $(seq 600); do
  if grep -q 'Application startup complete' "$LOG" || ! kill -0 $server 2>/dev/null; then break; fi
  sleep 1
done
grep -o 'NoTattle .* is on.*' "$LOG" || { tail -60 "$LOG"; stop "the server did not start with NoTattle"; }
python check.py | tee "$LOG.result" || { tail -60 "$LOG"; stop "check.py"; }
block result | diff - "$LOG.result" || stop "the page shows another result"
running || stop "the block manager does not run"
kill -INT -- -$server
for _ in $(seq 60); do kill -0 $server 2>/dev/null || break; sleep 1; done
if kill -0 $server 2>/dev/null; then stop "vLLM did not stop"; fi
for _ in $(seq 10); do running || break; sleep 1; done
if running; then stop "the block manager still runs"; fi
rm -r check.py system.txt
echo "verify: the page works"
exit
fi

if { part vllm || part web; } && [ "$(df --output=size -m /dev/shm | tail -1)" -lt 1000 ]; then
  stop "vLLM needs more shared memory than Docker gives by itself: docker run --shm-size 2g"
fi

step "1. The compiler is the pinned one"
echo "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  /opt/rattle/rattle/build/rattle" |
  sha256sum -c -

step "2. Our text takes no shortcut"
# Every folder with a BUILD.bazel is a crate of ours, so a new crate cannot be forgotten here.
mapfile -t BUILDS < <(find . -mindepth 2 -maxdepth 2 -name BUILD.bazel -not -path './bazel-*' | sed 's@^\./@@' | LC_ALL=C sort)
OURS=("${BUILDS[@]}")
for build in "${BUILDS[@]}"; do
  for folder in src specs proofs; do
    if [ -d "${build%BUILD.bazel}$folder" ]; then OURS+=("${build%BUILD.bazel}$folder"); fi
  done
done
[ "$(find . -name BUILD.bazel -not -path './bazel-*' | wc -l)" = "${#BUILDS[@]}" ] || stop "a crate is not in a folder at the top"
# Comments don't count. In code they start with //, in AnTT with --, and in Bazel files with #.
text() { grep -rn '' "${OURS[@]}" | sed -E 's@^([^:]*\.rt:[0-9]+:.*)//.*@\1@; s@^([^:]*\.antt:[0-9]+:)[[:space:]]*--.*@\1@; s@^([^:]*\.bazel:[0-9]+:)#.*@\1@'; }
BANNED='\b(unsafe|extern|asm|axioms?|Axiom|by_hand|proved|unproved|unproved_tests|proves_on_build|cc_deps|rust_deps|assume|panics_only_if|total_if)\b'
if text | grep -E "$BANNED"; then stop "a banned word is in our text"; fi
echo "no unsafe code, foreign code, axiom or unproved part"
# Rattle puts the word at the end of the name of some goals, as in `admit-index-requires`. That is no clause.
if text | grep -E '(^|[^-[:alnum:]_])requires($|[^[:alnum:]_])'; then stop "a function has a precondition"; fi
echo "no function has a requires clause, so no input is ruled out"
echo "crates that ours depend on: $(grep -ohE '"(//|@rattle//library)[^"]*"' "${BUILDS[@]}" | grep -v visibility | sort -u | xargs)"

if [ "$PART" = wheel ]; then
step "The package for vLLM"
PYTHONDONTWRITEBYTECODE=1 pack "${2:?a folder}"
exit
fi

if [ "$PART" = library ]; then
step "Rattle's own library"
bazel build "${BAZEL_FLAGS[@]}" --disk_cache="${2:?a folder}" @rattle//library/std:std
exit
fi

if part proofs; then
step "3. A clean build, with every proof"
bazel clean --expunge >"$LOG" 2>&1
start=$(date +%s)
status=0; bazel build "${BAZEL_FLAGS[@]}" //... >"$LOG" 2>&1 || status=$?
quiet "$LOG"
echo "bazel build //... exited with $status after $(($(date +%s) - start)) seconds"
[ "$status" = 0 ] || stop "the proved build"
[ -x bazel-bin/demo/demo.verdict ] || stop "the cache's demo has no verdict"
for name in story compare chat serve plug; do
  [ -x "bazel-bin/$name/$name.verdict" ] || stop "the program $name has no verdict"
done

step "4. The verdicts used no axiom"
# A verdict prints each axiom that it rests on, and writes the list to NAME.verdict.axioms.
if grep -i axiom "$LOG" || [ -n "$(find -L bazel-bin -maxdepth 2 -name '*.axioms' -size +0)" ]; then
  stop "a verdict rests on an axiom"
fi
echo "no axiom was printed, and no list of axioms was written"

step "5. The ordinary tests"
bazel test "${BAZEL_FLAGS[@]}" --test_output=all //cache:kvproof_test //engine:engine_test //server:server_test //blocks:blocks_test >"$LOG" 2>&1 || { cat "$LOG"; stop "the tests"; }
grep -E '^(ok|FAILED|failed|100000)|passed' "$LOG"

step "6. The demos: the cache alone, then the engine with the real model"
bazel-bin/demo/demo
(cd "$MODEL" && echo "b0a507e7ad0f626624f17112325e66691f9076d622e1d3274d103d00299f2696  stories260K.bin
037cb335abb25d1fa9e8ecae30ed2a3a8ace9302862ebcdc05d51a6bbb10c312  tok512.bin" | sha256sum -c -)
bazel-bin/story/story "$MODEL/stories260K.bin" "$MODEL/tok512.bin" story/sample.txt || stop "the program with the model"
fi

if part models; then
step "7. The chat model: its files, our tokens and scores against the reference, and the cache"
(cd "$CHAT" && echo "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c  model.safetensors
9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c  tokenizer.json
8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a  config.json" | sha256sum -c -)
bazel build "${BAZEL_FLAGS[@]}" //compare //chat //serve >"$LOG" 2>&1 || { cat "$LOG"; stop "the programs with the chat model"; }
bazel-bin/compare/compare "$CHAT" reference || stop "the comparison with the reference"
printf 'What is the capital of France?\nAnd of Italy?\n' | bazel-bin/chat/chat "$CHAT" || stop "the chat"

step "8. The server, over real connections"
serve/demo.sh bazel-bin/serve/serve "$CHAT" 2>&1 || stop "the server"
fi

# Builds an edited copy of our text, which has to be refused for the stated reasons, usually one.
refused() { # NAME PATTERN [REASONS]
  local status=0
  bazel build "${BAZEL_FLAGS[@]}" "$CRATE" >"$LOG" 2>&1 || status=$?
  [ "$status" != 0 ] || stop "the build accepted $1"
  grep -E '^error|^ +goal |^found ' "$LOG"
  # The build checks a crate with and without its tests at the same time, so it can report one error twice.
  # The line after an error has its place. The same error at the same place is one reason.
  [ "$(grep -A1 -E '^error' "$LOG" | grep -v '^--$' | paste - - | sort -u | wc -l)" = "${3:-1}" ] ||
    { cat "$LOG"; stop "$1 was not refused for exactly ${3:-1} reason(s)"; }
  grep -qE "$2" "$LOG" || { cat "$LOG"; stop "$1 was refused for another reason"; }
  echo "bazel build exited with $status: refused, as expected"
}

if part vllm || part web; then
step "9. The package for vLLM 0.36.0"
RUNS=$(mktemp -d)
# Modal adds its own Python packages to a machine through this variable. vLLM runs without them.
unset PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1
# Two lines name a file instead of a version: vLLM, and triton, whose address is in vLLM's own list.
for sha256 in e1e801079127b367afb9404728bc55ad78134ad55d0e1b0c463f64e72e08f083 693f657501e6d791e889d5fd880d3b84a9bf4d8f3087dbb685534bb8533361fa; do
  pip freeze 2>/dev/null | grep -q " @ .*#sha256=$sha256$" || stop "another file of vLLM or triton"
done
pip freeze 2>/dev/null | grep -v ' @ ' | diff - vllm_plugin/packages.txt || stop "another version of a Python package"
echo "vLLM $(python3 -c 'import importlib.metadata as m; print(m.version("vllm"))') and $(wc -l <vllm_plugin/packages.txt) packages, each with the version in vllm_plugin/packages.txt"
pack "$RUNS/wheel" >"$LOG" 2>&1 || { cat "$LOG"; stop "the package"; }
pip install --root-user-action=ignore --no-index --no-deps --quiet "$RUNS"/wheel/*.whl || stop "the installation of the package"
sha256sum "$RUNS"/wheel/*.whl | sed "s@$RUNS/wheel/@@"
fi
if part vllm; then
step "9a. The package, compared with vLLM's own block manager"
for program in cancel compare; do
  for which in own notattle; do
    LD_PRELOAD=/usr/local/lib/libiomp5.so python3 "vllm_plugin/$program.py" "$which" "$RUNS/$program-$which.json" >"$LOG" 2>&1 ||
      { tail -40 "$LOG"; stop "$program.py $which"; }
    grep -E '^(notattle|own|  )' "$LOG" || true
  done
  python3 "vllm_plugin/$program.py" check "$RUNS/$program-own.json" "$RUNS/$program-notattle.json" || stop "$program.py: the runs differ"
done
echo "The cancels again, with --no-async-scheduling:"
NOTATTLE_SYNC=1 LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/cancel.py notattle "$RUNS/cancel-sync.json" >"$LOG" 2>&1 ||
  { tail -40 "$LOG"; stop "cancel.py without async scheduling"; }
grep -E '^(notattle|  )' "$LOG" || true
python3 vllm_plugin/cancel.py check "$RUNS/cancel-own.json" "$RUNS/cancel-sync.json" || stop "cancel.py: the runs differ"
fi
if part web; then
step "9b. The package with the real cache memory, and with a real web server"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/memory.py "$CHAT" >"$LOG" 2>&1 || { tail -40 "$LOG"; stop "memory.py"; }
grep '^memory' "$LOG"
echo "The same with --no-async-scheduling:"
NOTATTLE_SYNC=1 LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/memory.py "$CHAT" >"$LOG" 2>&1 || { tail -40 "$LOG"; stop "memory.py"; }
grep '^memory' "$LOG"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/web.py "$CHAT" 2>"$LOG" || { cat "$LOG"; stop "web.py"; }
fi

if part proofs; then
step "10. The prover refuses a hole and a new axiom"
cp cache/proofs/Lib.antt "$LOG.lib"
printf '\nunfinished : (n m : ℕ) → n ≡ m\nunfinished n m = ?\n' >>cache/proofs/Lib.antt
refused "a hole" 'hole|goal'
cp "$LOG.lib" cache/proofs/Lib.antt
printf '\naxiom cheat : (n m : ℕ) → n ≡ m\n' >>cache/proofs/Lib.antt
refused "an axiom" 'axiom'
cp "$LOG.lib" cache/proofs/Lib.antt
fi

if [ "$PART" = all ] || [[ $PART = bugs-* ]]; then step "11. The planted bugs, one at a time"; fi
TABLE=$(mktemp)
# SOURCE and CRATE say which crate the next bugs are in.
SOURCE=cache/src/lib.rt
# A bug is refused at a goal that nothing proves, or at a step of a proof that we wrote by hand.
# For the second kind, STEP names the step (a `let` in cache/proofs/Lib.antt) that the bug makes false.
# CLAUSE is a clause of an ensures, or with a step it can be the name of another goal, such as a loop's.
# A bug that breaks two rules names the second CLAUSE and STEP too, and both have to fail. The second STEP is
# "goal" if nobody wrote a proof for that rule by hand.
plant() { # PATCH FUNCTION CLAUSE RULE [STEP [CLAUSE STEP]]
  local tests=${CRATE}_test
  printf '\n--- %s (breaks: %s)\n' "$1" "$4"
  git apply -p1 "bugs/$1.patch" || stop "bugs/$1.patch does not apply"
  # The lines of code that change.
  sed -n "\\@^+++ b/$SOURCE\$@,\$p" "bugs/$1.patch" | grep -E '^[-+] '
  if [ -z "${5:-}" ]; then
    refused "$1" "goal returns(-[A-Za-z0-9_-]+)?-clause-$3,"
    grep -qE "^error: \`$2\` has goals" "$LOG" || stop "$1 was refused in another function"
  else
    local proofs=${SOURCE%src/lib.rt}proofs/Lib.antt line place at=0
    local wanted=("$3 $5") lines goals=0
    if [ "${7:-}" = goal ]; then goals=1; elif [ -n "${6:-}" ]; then wanted+=("$6 $7"); fi
    refused "$1" "^ *--> $proofs:[0-9]+:" "$((${#wanted[@]} + goals))"
    if [ "$goals" = 1 ]; then
      grep -qE "^error: \`$2\` has goals" "$LOG" && grep -qE "goal returns(-[A-Za-z0-9_-]+)?-clause-$6," "$LOG" ||
        { cat "$LOG"; stop "$1 did not break the clause $6"; }
    fi
    # In the order of the file.
    mapfile -t lines < <(grep -oE -- "--> $proofs:[0-9]+" "$LOG" | grep -oE '[0-9]+$' | sort -nu)
    [ "${#lines[@]}" = "${#wanted[@]}" ] || { cat "$LOG"; stop "$1 was refused at another number of steps"; }
    for line in "${lines[@]}"; do
      place=$(head -n "$line" "$proofs" | awk '/^pub / { theorem = $2 } $1 == "let" { step = $2 } END { print theorem, step }')
      echo "The proof fails at: $place"
      [[ $place =~ ^$2-(returns(-[A-Za-z0-9_-]+)?-clause-)?${wanted[$at]}$ ]] || { cat "$LOG"; stop "$1 was refused at another step"; }
      at=$((at + 1))
    done
  fi

  # A buggy crate has no proof, so only an unproved build can run the tests on it.
  # That build is evidence about the tests alone.
  tar -cf "$LOG.builds" "${BUILDS[@]}"
  sed -i -E 's/^(    name = "(kvproof|engine|model|server|blocks)(_test)?",)$/\1\n    proved = False,/' "${BUILDS[@]}"
  local status=0 caught
  bazel test "${BAZEL_FLAGS[@]}" --test_output=all "$tests" >"$LOG" 2>&1 || status=$?
  grep -qE '[0-9]+ passed, [0-9]+ failed' "$LOG" || { cat "$LOG"; stop "the tests did not run on $1"; }
  grep -E '^FAILED|^failed|passed,' "$LOG" | sort -u
  caught=$(grep -oE '[0-9]+ failed' "$LOG" | head -1)
  if [ "$status" = 0 ]; then caught="none: missed"; else caught="${caught% failed} of $(grep -c '^#\[test\]' "${SOURCE%lib.rt}tests.rt")"; fi
  tar -xf "$LOG.builds"
  git apply -R -p1 "bugs/$1.patch"
  printf '| %-55s | refused: %-19s | %-15s |\n' "$1" "$3" "$caught" >>"$TABLE"
}
if part bugs-cache; then
plant 1_no_owner_check             impl-Cache-find       isolation        "isolation"
plant 2_hash_only_match            impl-Cache-find       exact            "exact match"
plant 3_lookup_always_empty        impl-Cache-find       useful           "usefulness"
plant 4_insert_saves_wrong_owner   impl-Cache-insert     honest           "honest inserts"
plant 5_no_scrub_on_delete         release               scrubbed         "scrubbing"
plant 6_lookup_returns_whole_block impl-Cache-read       exact_data       "exact data"
plant 7_delete_ignores_owner       is_for                owner_and_tokens "honest delete"
plant 8_delete_leaves_a_copy       impl-Cache-remove_all honest           "honest delete"
plant 9_insert_picks_used_block    impl-Cache-pick       unused           "no sharing"
plant 10_lookup_prefers_the_last_entry   impl-Cache-find first            "no influence"
fi
if part bugs-engine; then
CRATE=//engine:engine SOURCE=engine/src/lib.rt
plant 11_engine_looks_up_as_wrong_user   start           right_context    "right context"
plant 12_engine_saves_private_as_public  keep            honest           "honest saving"
plant 13_engine_loads_a_non_prefix       start           right_context    "right context"
plant 14_engine_keeps_working_memory     load            clean            "clean start"
fi
if part bugs-server; then
CRATE=//server:server SOURCE=server/src/lib.rt
plant 15_server_takes_no_key_as_user_0     admit   right_user   "right user"
plant 16_server_matches_the_start_of_a_key user_of exact        "exact key"    is
plant 17_server_keeps_the_last_user        admit   right_user   "right user"   who
plant 18_server_cuts_a_long_prompt         impl-Server-M-respond right_answer "right answer" prompted
plant 19_server_repeats_the_last_response  impl-Server-M-respond right_answer "right answer" sent
plant 20_server_saves_for_everybody        impl-Server-M-respond right_answer "right answer" saved
fi
if part bugs-blocks; then
CRATE=//blocks:blocks SOURCE=blocks/src/lib.rt
plant 21_removing_one_holder_frees_a_shared_block  mark               each-preserved      "no early reuse"         next
plant 22_cancel_leaves_unfilled_blocks_findable    impl-Manager-begin honest              "failure is not success"
plant 23_cancel_frees_blocks_during_a_transfer     impl-Manager-used  jobs-preserved      "no early reuse"         holds_none
plant 24_transfer_starts_from_released_blocks      impl-Manager-begin honest              "late messages"
plant 25_late_done_ends_newer_work                 impl-Manager-job   found               "late messages"
plant 26_rejected_work_counts_as_filled            impl-Manager-end   invariant_of-self-3 "failure is not success" filled_before gives_up is
plant 27_same_hash_counts_as_same_text             find               right               "right content"
plant 28_lookup_drops_the_user                     find               right               "same user"
plant 29_request_waits_for_another_user            will_fill          exact               "right wait"
plant 30_request_waits_for_a_cancelled_one         impl-Manager-wait  right               "right wait"
plant 31_unfilled_block_is_given_out               impl-Manager-look  right               "right content"
plant 32_text_after_the_public_text_is_public      public_blocks     right               "only the operator's text"
plant 33_request_makes_its_own_text_public         impl-Manager-start invariant_of-self  "only the operator's text" operator honest goal
plant 34_next_step_starts_where_the_last_finished_one_stopped impl-Manager-begin honest "one writer"
plant 35_end_of_a_later_step_counts_for_the_earlier_ones      impl-Manager-end invariant_of-self-3 "one writer" later
plant 36_step_counts_as_done_before_its_tokens_are_known      impl-Manager-end invariant_of-self-3 "right content" known_ only_right known_
fi

step "Result"
if [ -s "$TABLE" ]; then
  echo "| Planted bug                                             | Proved build                 | Tests that fail |"
  echo "|---------------------------------------------------------|------------------------------|-----------------|"
  cat "$TABLE"
fi
if [ "$PART" = all ]; then echo "verify: all steps gave the expected result"; else echo "verify: the part $PART gave the expected result"; fi
