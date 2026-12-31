#!/bin/bash
# Tests the package with vLLM on one NVIDIA GPU: `gpu.sh FOLDER WHAT`. WHAT is `tests`, `speed` (the small model),
# `speed-large` or `all`, `pair` for two vLLM processes on two GPUs, or `timing` for what the time of an answer tells. notebook.py packs it into a notebook for a free GPU, where a session can be too short for all.
# It writes FOLDER/report.txt. A part that fails does not stop the others, and the last line says how many failed.
# It needs the package in dist/, the internet, and a machine that nothing else uses, because it writes to /opt/smol.
set -uo pipefail
cd "$(dirname "$0")/.."
OUT=$(realpath -m "$1")
WHAT=${2:-all}
case $WHAT in tests | speed | speed-large | all | pair | timing) ;; *) echo "gpu.sh: no $WHAT" >&2; exit 2 ;; esac
mkdir -p "$OUT"
REPORT=$OUT/report.txt
: >"$REPORT"
FAILED=0
QUICK=${NOTATTLE_QUICK:-}
say() { echo "$*" | tee -a "$REPORT"; }
end() { say ""; say "FAILED PARTS: $FAILED"; exit $((FAILED > 0)); }

# Runs one part, and puts its lines without vLLM's own messages into the report.
part() { # NAME MINUTES COMMAND...
  local name=$1 log="$OUT/$(tr -cs '[:alnum:].\n' - <<<"$1").log" minutes=$2 begin=$SECONDS status
  shift 2
  say ""; say "=== $name"
  timeout -k 30 "${minutes}m" "$@" >"$log" 2>&1
  status=$?
  grep -vE '^\(|^\[|^(INFO|WARNING|ERROR|DEBUG) |^Requirement|^Collecting|^ +(Downloading|Using)|^Downloading|^Installing|it/s|\?it|B/s|^Successfully installed|HF_TOKEN|^$' "$log" | tail -45 | cut -c1-400 | tee -a "$REPORT"
  if [ $status = 0 ]; then say "PASSED: $name, $(((SECONDS - begin) / 60)) minutes"; else
    FAILED=$((FAILED + 1)); tail -40 "$log" | cut -c1-400 | tee -a "$REPORT"; say "FAILED: $name, exit status $status"
  fi
  return $status
}

# A notebook brings Python packages and CUDA libraries of its own. vLLM comes with the ones that it needs.
unset PYTHONPATH MPLBACKEND
export LD_LIBRARY_PATH=$(tr ':' '\n' <<<"${LD_LIBRARY_PATH:-}" | grep -viE '/cuda|^$' | paste -sd:)
export CUDA_VISIBLE_DEVICES=0 PYTHONDONTWRITEBYTECODE=1 VLLM_NO_USAGE_STATS=1 HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_PROGRESS_BARS=1

say "NoTattle on a GPU, $WHAT, $(date -u +%F), files from commit $(cat COMMIT 2>/dev/null || echo unknown)"
if [ -z "$QUICK" ]; then
  say "GPU: $(nvidia-smi --id=0 --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>&1)"
  cuda=$(nvidia-smi 2>/dev/null | grep -oE 'CUDA[^:]*Version: *[0-9.]+' | grep -oE '[0-9]+\.[0-9]+' | head -1)
  say "The driver supports CUDA ${cuda:-(none found)}"
  if [ "${cuda%%.*}" -ge 13 ] 2>/dev/null; then :; else say "vLLM 0.36.0 needs a driver for CUDA 13."; FAILED=1; end; fi
fi
say "Processor: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2), $(nproc) cores. Shared memory: $(df -h --output=size /dev/shm | tail -1)"

# The page makes its environment with Python's own tool, which Debian and Ubuntu pack apart.
python3 -c 'import ensurepip' 2>/dev/null || (apt-get update && apt-get install -y "python3-venv" "python$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')-venv") >/dev/null 2>&1
if [ "$WHAT" = tests ] || [ "$WHAT" = all ]; then
  part "commands of the page" 60 bash verify.sh page || [ -x ~/notattle-env/bin/vllm ] || end
else
  part "installation" 40 bash -c 'python3 -m venv ~/notattle-env && ~/notattle-env/bin/pip install --quiet dist/notattle_vllm-*.whl' || end
fi
. ~/notattle-env/bin/activate
say "$(pip list 2>/dev/null | grep -E '^(vllm|torch|transformers|notattle[-_]vllm) ' | tr -s ' ' | paste -sd,)"

fetch() { # NAME REVISION FOLDER
  python - "$@" <<'PYTHON'
import sys
from huggingface_hub import snapshot_download
name, revision, folder = sys.argv[1:]
snapshot_download(name, revision=revision, local_dir=folder, allow_patterns=["*.safetensors", "*.json"], ignore_patterns=["onnx/*", "runs/*"])
PYTHON
}
export -f fetch
[ -d /opt/smol ] || [ "$WHAT" = speed-large ] || part "small model" 10 bash -c 'fetch "$@"' _ HuggingFaceTB/SmolLM2-135M-Instruct 12fd25f77366fa6b3b4b768ec3050bf629380bac /opt/smol

speed() { # NAME MODEL ROUNDS [PROGRAM]
  export NOTATTLE_ROUNDS=$3
  local files=() turn setting
  # The settings take turns, so a slow phase of the machine does not hit only one of them.
  for turn in $(seq "${QUICK:-3}"); do
    for setting in own notattle; do
      part "speed, $1, $setting $turn" 30 python "vllm_plugin/${4:-speed.py}" "$2" $setting "$OUT/speed-$1-$setting-$turn.json" && files+=("$OUT/speed-$1-$setting-$turn.json")
    done
    # After each turn, because a free session can end at any time.
    part "speed table, $1, after turn $turn" 2 python vllm_plugin/speed.py check "${files[@]}"
  done
}
if [ "$WHAT" = pair ]; then
export CUDA_VISIBLE_DEVICES=0,1
say "Second GPU: $(nvidia-smi --id=1 --query-gpu=name,memory.total --format=csv,noheader 2>&1)"
part "NIXL" 10 pip install --no-deps --require-hashes -r vllm_plugin/nixl.txt || end
part "memory of both processes" 30 python vllm_plugin/pair_memory.py /opt/smol
part "two servers" 60 python vllm_plugin/pair.py /opt/smol
speed "two GPUs 135M" /opt/smol 3 pair_speed.py
if [ -n "$QUICK" ]; then end; fi
part "larger model" 20 bash -c 'fetch "$@"' _ HuggingFaceTB/SmolLM2-1.7B-Instruct 31b70e2e869a7173562077fd711b654946d38674 /opt/smol-large && speed "two GPUs 1.7B" /opt/smol-large 2 pair_speed.py
end
fi
if [ "$WHAT" = timing ]; then
part "larger model" 20 bash -c 'fetch "$@"' _ HuggingFaceTB/SmolLM2-1.7B-Instruct 31b70e2e869a7173562077fd711b654946d38674 /opt/smol-large || end
for setting in notattle user nobody leak; do part "timing, 1.7B, $setting" 150 python vllm_plugin/timing.py /opt/smol-large $setting 400 300; done
end
fi
if [ "$WHAT" = tests ] || [ "$WHAT" = all ]; then
part "real memory" 30 python vllm_plugin/memory.py /opt/smol
part "real memory, without async scheduling" 30 env NOTATTLE_SYNC=1 python vllm_plugin/memory.py /opt/smol
part "web server" 40 python vllm_plugin/web.py /opt/smol
runs=()
for which in own notattle; do
  part "cancels, $which" 20 python vllm_plugin/cancel.py $which "$OUT/cancel-$which.json" && runs+=("$OUT/cancel-$which.json")
done
part "same answers" 2 python vllm_plugin/cancel.py check "${runs[@]}"
fi

if [ "$WHAT" = speed ] || [ "$WHAT" = all ]; then speed 135M /opt/smol 5; fi
if [ -z "$QUICK" ] && { [ "$WHAT" = speed-large ] || [ "$WHAT" = all ]; }; then
  part "larger model" 20 bash -c 'fetch "$@"' _ HuggingFaceTB/SmolLM2-1.7B-Instruct 31b70e2e869a7173562077fd711b654946d38674 /opt/smol-large && speed 1.7B /opt/smol-large 2
fi
end
