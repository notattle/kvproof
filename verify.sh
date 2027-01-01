#!/bin/bash
# Proves, tests and attacks the block manager, and runs it inside vLLM. Run it only in a container, because it edits the files here while it plants bugs. The Dockerfile does that.
# It exits with 0 only if every step below gives the expected result.
#
#     verify.sh          runs everything
#     verify.sh PART     runs steps 1 and 2 and one part: proofs, vllm, web, pair, demo or bugs
#     verify.sh docs     checks only the documents. It changes nothing and needs no container.
#     verify.sh wheel FOLDER   runs steps 1 and 2, and puts the package for vLLM in the folder
#     verify.sh library FOLDER   runs steps 1 and 2, checks Rattle's own library, and saves these results in the folder.
#                        If a later part finds the folder as /library, it does not check the library again. The parts
#                        proofs and all never use it, so they check everything from zero.
#     verify.sh try VERSION [PART]   runs the parts vllm, web, pair and demo with another version of vLLM, or one of them, and goes
#                        on after a failure. It needs Docker, and no container.
#     verify.sh page     runs the commands of docs/vllm.md, on a GPU if there is one. It needs no container, only the
#                        package in dist/, or its address in the variable PACKAGE. It makes a Python environment in
#                        the home folder.
set -euo pipefail
cd "$(dirname "$0")"

PART=${1:-all}
case $PART in all | docs | proofs | vllm | web | pair | demo | bugs | wheel | library | page | try) ;; *) echo "verify: no part $PART" >&2; exit 2 ;; esac
part() { [ "$PART" = all ] || [ "$PART" = "$1" ]; }

BAZEL_FLAGS=(--curses=no --show_progress_rate_limit=60)
# Bazel uses a saved result only if the program, its options and all its input files are exactly the same.
if [ -d /library ] && [ "$PART" != proofs ] && [ "$PART" != all ]; then BAZEL_FLAGS+=(--disk_cache=/library); fi
LOG=$(mktemp)
# The image has the files of a small chat model here.
CHAT=/opt/smol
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

# What the pages show as our code is our code.
code = {line.strip() for line in open("blocks/src/lib.rt", encoding="utf-8")}
for page in pages:
    for block in re.findall(r"^```rattle\n(.*?)^```", text[page], re.M | re.S):
        problems += [f"{page}: blocks/src/lib.rt has no line {line.strip()}" for line in block.splitlines() if line.strip() not in code]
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
# The package, the image for the tests and the setup name the same version of vLLM.
version = re.search(r'^VLLM = "(.*)"', open("vllm_plugin/src/notattle_vllm/__init__.py").read(), re.M)[1]
for file, line in (("Dockerfile", f"ARG VLLM={version}\n"), ("docs/vllm.md", f"exactly vLLM {version}."), ("CHANGELOG.md", f"For vLLM {version}.")):
    if line not in open(file, encoding="utf-8").read():
        problems.append(f"{file} names another version of vLLM than {version}")
print("\n".join(problems) or f"{len(pages)} pages: every link works, and the counts fit")
sys.exit(bool(problems))
PYTHON
fi
if [ "$PART" = docs ]; then echo "verify: the part docs gave the expected result"; exit; fi

if [ "$PART" = try ]; then
version=${2:?a version of vLLM} results=()
step "Our tests with vLLM $version"
# Without a token, GitHub answers only a few of these questions for each address, and its own machines share theirs.
curl -fsSL --retry 3 ${GH_TOKEN:+-H "Authorization: Bearer $GH_TOKEN"} -o "$LOG" "https://api.github.com/repos/vllm-project/vllm/releases/tags/v$version" ||
  stop "GitHub does not say what vLLM $version has"
read -r file sha256 < <(
  python3 -c 'import json, sys
for one in json.load(sys.stdin)["assets"]:
    if "+cpu-" in one["name"] and one["name"].endswith("x86_64.whl"): print(one["name"].replace("+", "%2B"), one["digest"].removeprefix("sha256:"))' <"$LOG") ||
  stop "vLLM $version has no package for a CPU"
docker build -t "notattle-try:$version" --build-arg VLLM="$version" --build-arg VLLM_FILE="$file" --build-arg VLLM_SHA256="$sha256" \
  --build-arg PACKAGES=/dev/null . || stop "the image with vLLM $version"
step "The parts of vLLM that the adapter needs"
if docker run --rm "notattle-try:$version" python3 vllm_plugin/parts.py; then results+=("the parts of vLLM: as we know them"); else results+=("the parts of vLLM: changed"); fi
for one in ${3:-vllm web pair demo}; do
  if docker run --rm --shm-size 2g "notattle-try:$version" bash verify.sh "$one"; then results+=("$one: passed"); else results+=("$one: FAILED"); fi
done
step "The result with vLLM $version"
printf '%s\n' "${results[@]}"
case "${results[*]}" in *FAILED*) exit 1 ;; esac
exit
fi

if [ "$PART" = page ]; then
step "The commands of docs/vllm.md"
# A block of code on the page has a name after its language, such as: ```sh install
block() { awk -v name="$1" '$1 ~ /^```/ { if (on) exit; on = ($2 == name); next } on { sub(/^   /, ""); print }' docs/vllm.md; }
for name in environment cpu install text serve check result nixl pair pair-check pair-result; do [ -n "$(block "$name")" ] || stop "the page has no block $name"; done
running() { pgrep -f '/notattle_vllm/plug [0-9]' >/dev/null; }
{ block environment; nvidia-smi -L >/dev/null 2>&1 || block cpu; block install; block text; } >"$LOG.setup"
# The page installs the package by its name. This makes pip take the one that we test.
PACKAGE=${PACKAGE:-file://$(ls "$PWD"/dist/notattle_vllm-*.whl)}
echo "notattle-vllm @ $PACKAGE" >"$LOG.package"
export PIP_CONSTRAINT=$LOG.package
set +u; . "$LOG.setup" || stop "the setup"; set -u
unset PIP_CONSTRAINT
pip freeze | grep -F "notattle-vllm @ ${PACKAGE%%#*}" || stop "pip took another package"
trap 'kill -9 -- -$server 2>/dev/null || true' EXIT
# Starts the servers of one block, runs the program of another one, compares what it prints, and stops the servers.
try() { # SERVERS HOW_MANY PROGRAM RESULT
  block "$3" >check.py
  block "$1" >"$LOG.serve"
  setsid bash "$LOG.serve" >"$LOG" 2>&1 &
  server=$!
  for _ in $(seq 600); do
    if [ "$(grep -c 'Application startup complete' "$LOG")" = "$2" ] || ! kill -0 $server 2>/dev/null; then break; fi
    sleep 1
  done
  [ "$(grep -o 'NoTattle .* is on.*' "$LOG" | tee /dev/stderr | wc -l)" = "$2" ] || { tail -60 "$LOG"; stop "the servers of $1 did not start with NoTattle"; }
  python check.py | tee "$LOG.result" || { tail -60 "$LOG"; stop "the program $3"; }
  block "$4" | diff - "$LOG.result" || stop "the page shows another result for $3"
  running || stop "the block manager does not run"
  kill -INT -- -$server
  for _ in $(seq 60); do pgrep -g $server >/dev/null || break; sleep 1; done
  if pgrep -ag $server; then tail -60 "$LOG"; stop "vLLM did not stop"; fi
  for _ in $(seq 10); do running || break; sleep 1; done
  if running; then stop "the block manager still runs"; fi
}
try serve 1 check result
if [ "$(nvidia-smi -L 2>/dev/null | wc -l)" = 1 ]; then echo "not run, because it needs two GPUs: the commands for two processes"; else
  block nixl >"$LOG.setup"; . "$LOG.setup" || stop "the installation of NIXL"
  try pair 2 pair-check pair-result
fi
rm -r check.py system.txt
echo "verify: the page works"
exit
fi

if { part vllm || part web || part pair || part demo; } && [ "$(df --output=size -m /dev/shm | tail -1)" -lt 1000 ]; then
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
# The proof speaks about the events in blocks/specs/Lib.antt. `answer` promises that nothing else happens to a manager, so a
# program has to change it only through `answer`. The functions of a manager are private, and these are the public ones:
[ "$(text | grep '^blocks/src/' | grep -v '^blocks/src/\(once\|slow\|tests\).rt' | grep -oE 'pub fn [a-z_]+' | xargs)" = "pub fn manager pub fn answer" ] ||
  stop "blocks has another public function than manager and answer"
grep -A1 -E '^pub fn answer\(manager: &mut Manager, ' blocks/src/read.rt | grep -qxF '    ensures steps { specs.Steps manager.old manager.new }' ||
  stop "answer does not promise that only events happen"
echo "the only public functions of blocks are manager and answer, and answer promises that only events happen"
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
[ -x bazel-bin/plug/plug.verdict ] || stop "the program plug has no verdict"

step "4. The verdicts used no axiom"
# A verdict prints each axiom that it rests on, and writes the list to NAME.verdict.axioms.
if grep -i axiom "$LOG" || [ -n "$(find -L bazel-bin -maxdepth 2 -name '*.axioms' -size +0)" ]; then
  stop "a verdict rests on an axiom"
fi
echo "no axiom was printed, and no list of axioms was written"

step "5. The ordinary tests"
bazel test "${BAZEL_FLAGS[@]}" --test_output=all //blocks:blocks_test >"$LOG" 2>&1 || { cat "$LOG"; stop "the tests"; }
grep -E '^(ok|FAILED|failed|100000)|passed' "$LOG"
fi

# Builds an edited copy of our text, which has to be refused for the stated reasons, usually one.
refused() { # NAME PATTERN [REASONS]
  local status=0
  bazel build "${BAZEL_FLAGS[@]}" //blocks >"$LOG" 2>&1 || status=$?
  [ "$status" != 0 ] || stop "the build accepted $1"
  grep -E '^error|^ +goal |^found ' "$LOG"
  # The build checks a crate with and without its tests at the same time, so it can report one error twice.
  # The line after an error has its place. The same error at the same place is one reason.
  [ "$(grep -A1 -E '^error' "$LOG" | grep -v '^--$' | paste - - | sort -u | wc -l)" = "${3:-1}" ] ||
    { cat "$LOG"; stop "$1 was not refused for exactly ${3:-1} reason(s)"; }
  grep -qE "$2" "$LOG" || { cat "$LOG"; stop "$1 was refused for another reason"; }
  echo "bazel build exited with $status: refused, as expected"
}

if part vllm || part web || part pair || part demo; then
VLLM=$(sed -n 's/^VLLM = "\(.*\)"/\1/p' vllm_plugin/src/notattle_vllm/__init__.py)
step "6. The package for vLLM $VLLM"
RUNS=$(mktemp -d)
export PYTHONDONTWRITEBYTECODE=1
if [ "$VLLM" != "$(sed -n 's/^ARG VLLM=//p' Dockerfile)" ]; then echo "a trial of vLLM $VLLM, so its packages and parts are not compared here"; else
# Two lines name a file instead of a version: vLLM, and triton, whose address is in vLLM's own list.
for sha256 in e1e801079127b367afb9404728bc55ad78134ad55d0e1b0c463f64e72e08f083 693f657501e6d791e889d5fd880d3b84a9bf4d8f3087dbb685534bb8533361fa; do
  pip freeze 2>/dev/null | grep -q " @ .*#sha256=$sha256$" || stop "another file of vLLM or triton"
done
pip freeze 2>/dev/null | grep -v ' @ ' | diff - vllm_plugin/packages.txt || stop "another version of a Python package"
echo "vLLM $(python3 -c 'import importlib.metadata as m; print(m.version("vllm"))') and $(wc -l <vllm_plugin/packages.txt) packages, each with the version in vllm_plugin/packages.txt"
python3 vllm_plugin/parts.py || stop "a part of vLLM changed"
fi
pack "$RUNS/wheel" >"$LOG" 2>&1 || { cat "$LOG"; stop "the package"; }
pip install --root-user-action=ignore --no-index --no-deps --quiet "$RUNS"/wheel/*.whl || stop "the installation of the package"
sha256sum "$RUNS"/wheel/*.whl | sed "s@$RUNS/wheel/@@"
fi
if part vllm; then
step "6a. The package, compared with vLLM's own block manager"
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
step "6b. The package with the real cache memory, and with a real web server"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/memory.py "$CHAT" >"$LOG" 2>&1 || { tail -40 "$LOG"; stop "memory.py"; }
grep '^memory' "$LOG"
echo "The same with --no-async-scheduling:"
NOTATTLE_SYNC=1 LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/memory.py "$CHAT" >"$LOG" 2>&1 || { tail -40 "$LOG"; stop "memory.py"; }
grep '^memory' "$LOG"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/web.py "$CHAT" 2>"$LOG" || { cat "$LOG"; stop "web.py"; }
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/timing.py "$CHAT" check 60 80 2>"$LOG" || { cat "$LOG"; stop "timing.py"; }
fi
if part pair || part demo; then
# All parts before this one run without NIXL.
pip install --root-user-action=ignore --no-deps --require-hashes --quiet -r vllm_plugin/nixl.txt || stop "the installation of NIXL"
fi
if part pair; then
step "6c. Two vLLM processes that share the work"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/pair_memory.py "$CHAT" >"$LOG" 2>&1 || { tail -60 "$LOG"; stop "pair_memory.py"; }
grep '^memory of both' "$LOG"
echo "The same with --no-async-scheduling:"
NOTATTLE_SYNC=1 LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/pair_memory.py "$CHAT" >"$LOG" 2>&1 || { tail -60 "$LOG"; stop "pair_memory.py"; }
grep '^memory of both' "$LOG"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/pair.py "$CHAT" 2>"$LOG" || { cat "$LOG"; stop "pair.py"; }
fi
if part demo; then
step "6d. The demo of the README"
LD_PRELOAD=/usr/local/lib/libiomp5.so python3 vllm_plugin/demo.py "$CHAT" 2>"$LOG" || { cat "$LOG"; stop "demo.py"; }
fi

if part proofs; then
step "7. The prover refuses a hole and a new axiom"
cp blocks/proofs/Lib.antt "$LOG.lib"
printf '\nunfinished : (n m : ℕ) → n ≡ m\nunfinished n m = ?\n' >>blocks/proofs/Lib.antt
refused "a hole" 'hole|goal'
cp "$LOG.lib" blocks/proofs/Lib.antt
printf '\naxiom cheat : (n m : ℕ) → n ≡ m\n' >>blocks/proofs/Lib.antt
refused "an axiom" 'axiom'
cp "$LOG.lib" blocks/proofs/Lib.antt
fi

TABLE=$(mktemp)
# A bug is refused at a goal that nothing proves, or at a step of a proof that we wrote by hand.
# For the second kind, STEP names the step (a `let` in blocks/proofs/Lib.antt) that the bug makes false.
# CLAUSE is a clause of an ensures, or with a step it can be the name of another goal, such as a loop's.
# A bug that breaks more rules names each other CLAUSE and STEP too, in the order of the proofs, and all have to fail.
# Such a STEP is "goal" if nobody wrote a proof for that rule by hand.
plant() { # PATCH FUNCTION CLAUSE RULE [STEP [CLAUSE STEP]...]
  printf '\n--- %s (breaks: %s)\n' "$1" "$4"
  git apply -p1 "bugs/$1.patch" || stop "bugs/$1.patch does not apply"
  # The lines of code that change.
  sed -n '\@^+++ b/blocks/src/@,$p' "bugs/$1.patch" | grep -E '^[-+] '
  if [ -z "${5:-}" ]; then
    refused "$1" "goal returns(-[A-Za-z0-9_-]+)?-clause-$3,"
    grep -qE "^error: \`$2\` has goals" "$LOG" || stop "$1 was refused in another function"
  else
    local proofs=blocks/proofs/Lib.antt line place at=0
    local wanted=("$3 $5") lines goals=0 goal="" rest=("${@:6}")
    while [ "${#rest[@]}" -gt 0 ]; do
      if [ "${rest[1]}" = goal ]; then goals=1 goal=${rest[0]}; else wanted+=("${rest[0]} ${rest[1]}"); fi
      rest=("${rest[@]:2}")
    done
    refused "$1" "^ *--> $proofs:[0-9]+:" "$((${#wanted[@]} + goals))"
    if [ "$goals" = 1 ]; then
      grep -qE "^error: \`$2\` has goals" "$LOG" && grep -qE "goal returns(-[A-Za-z0-9_-]+)?-clause-$goal," "$LOG" ||
        { cat "$LOG"; stop "$1 did not break the clause $goal"; }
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
  cp blocks/BUILD.bazel "$LOG.build"
  sed -i -E 's/^(    name = "blocks(_test)?",)$/\1\n    proved = False,/' blocks/BUILD.bazel
  local status=0 caught
  bazel test "${BAZEL_FLAGS[@]}" --test_output=all //blocks:blocks_test >"$LOG" 2>&1 || status=$?
  grep -qE '[0-9]+ passed, [0-9]+ failed' "$LOG" || { cat "$LOG"; stop "the tests did not run on $1"; }
  grep -E '^FAILED|^failed|passed,' "$LOG" | sort -u
  caught=$(grep -oE '[0-9]+ failed' "$LOG" | head -1)
  if [ "$status" = 0 ]; then caught="none: missed"; else caught="${caught% failed} of $(grep -c '^#\[test\]' blocks/src/tests.rt)"; fi
  cp "$LOG.build" blocks/BUILD.bazel
  git apply -R -p1 "bugs/$1.patch"
  printf '| %-55s | refused: %-19s | %-15s |\n' "$1" "$3" "$caught" >>"$TABLE"
}
if part bugs; then
step "8. The planted bugs, one at a time"
plant 1_removing_one_holder_frees_a_shared_block  mark               each-preserved      "no early reuse"         next
plant 2_cancel_leaves_unfilled_blocks_findable    impl-Manager-work  happens             "failure is not success"
plant 3_cancel_frees_blocks_during_a_transfer     impl-Manager-used  jobs-preserved      "no early reuse"         holds_none
plant 4_transfer_starts_from_released_blocks      impl-Manager-work  happens             "late messages"
plant 5_late_done_ends_newer_work                 impl-Manager-job   found               "late messages"
plant 6_rejected_work_counts_as_filled            impl-Manager-finish   invariant_of-self-3 "failure is not success" filled_before gives_up is happens completes
plant 7_same_hash_counts_as_same_text             find               right               "right content"
plant 8_lookup_drops_the_user                     find               right               "same user"
plant 9_request_waits_for_another_user            will_fill          exact               "right wait"
plant 10_request_waits_for_a_cancelled_one         impl-Manager-wait  right               "right wait"
plant 11_unfilled_block_is_given_out               impl-Manager-look  right               "right content"
plant 12_text_after_the_public_text_is_public      public_blocks     right               "only the operator's text"
plant 13_request_makes_its_own_text_public         impl-Manager-start invariant_of-self  "only the operator's text" operator happens goal
plant 14_next_step_starts_where_the_last_finished_one_stopped impl-Manager-work happens "one writer"
plant 15_end_of_a_later_step_counts_for_the_earlier_ones      impl-Manager-finish invariant_of-self-3 "one writer" later happens completes
plant 16_step_counts_as_done_before_its_tokens_are_known      impl-Manager-finish invariant_of-self-3 "right content" known_ happens known_
plant 17_transfer_for_another_user_is_accepted     impl-Manager-receive happens          "same transfer"
plant 18_transfer_of_another_text_with_the_same_length_is_accepted impl-Manager-receive happens "same transfer"
plant 19_sender_frees_its_blocks_when_the_transfer_starts impl-Manager-send happens        "no early reuse"
plant 20_sender_offers_tokens_that_are_not_written_yet    impl-Manager-send happens        "only written tokens"
plant 21_message_for_another_user_is_accepted      impl-Manager-accept right             "same transfer"
plant 22_message_is_used_a_second_time             once-impl-Memory-use_once once        "only once" yes_
plant 23_full_memory_forgets_a_used_message        once-note          kept                "only once" rises
plant 24_new_function_forgets_the_used_messages    read-one           step                "only once" an_event
plant 25_new_function_gives_away_blocks_that_work_still_reads impl-Manager-take_over happens "no early reuse"
plant 26_transfer_starts_without_a_yes             impl-Manager-receive happens          "only once"
plant 27_sender_says_yes_after_it_freed_the_blocks impl-Manager-confirm happens          "the sender's yes"
plant 28_sender_says_yes_twice                     impl-Manager-confirm happens          "the sender's yes"
plant 29_receiver_uses_blocks_without_a_yes        impl-Manager-end    happens           "the sender's yes"
fi

step "Result"
if [ -s "$TABLE" ]; then
  echo "| Planted bug                                             | Proved build                 | Tests that fail |"
  echo "|---------------------------------------------------------|------------------------------|-----------------|"
  cat "$TABLE"
fi
if [ "$PART" = all ]; then echo "verify: all steps gave the expected result"; else echo "verify: the part $PART gave the expected result"; fi
