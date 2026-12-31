"""Packs the package and its GPU tests into one notebook for Kaggle or Google Colab: `notebook.py WHEEL WHAT OUT.ipynb`.

WHAT says which tests to run, as in gpu.sh.

The notebook unpacks the files and runs gpu.sh. It has no key and no data of a person.
"""

import base64
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
FILES = ["verify.sh", "docs/vllm.md", *(f"vllm_plugin/{name}" for name in ("gpu.sh", "cancel.py", "compare.py", "memory.py", "overlap.py", "speed.py", "timing.py", "web.py", "faults.py", "nixl.txt", "pair.py", "pair_memory.py", "pair_speed.py"))]

INTRO = """# NoTattle on a GPU

This notebook tests the [NoTattle](https://github.com/notattle/notattle) package for vLLM 0.36.0 on NVIDIA GPUs.

1. Turn on a GPU (on Kaggle: Settings, Accelerator, GPU T4 x2) and the internet.
2. Run it from start to end. On Kaggle, Save Version with "Save & Run All" also works after you close the page.
3. The last lines are the report. It is also in the file `notattle/report.txt`.

The long text in the next cell is the package and its tests. `notebook.py` in the repository made it.
"""

CODE = '''import base64, io, pathlib, subprocess, tarfile

FILES = """
{files}
"""
base = next((p for p in map(pathlib.Path, ("/kaggle/working", "/content")) if p.is_dir()), pathlib.Path.cwd())
work, out = pathlib.Path("/tmp/notattle"), base / "notattle"
with tarfile.open(fileobj=io.BytesIO(base64.b64decode(FILES))) as tar:
    tar.extractall(work, filter="data")
run = subprocess.Popen(["bash", str(work / "vllm_plugin/gpu.sh"), str(out), "{what}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
for line in run.stdout:
    print(line, end="", flush=True)
run.wait()
'''

REPORT = 'print((out / "report.txt").read_text())'


def git(*arguments: str) -> str:
    return subprocess.run(["git", "-C", ROOT, *arguments], check=True, capture_output=True, text=True).stdout.strip()


def main(wheel: str, what: str, out: str) -> None:
    commit = git("rev-parse", "HEAD") + (" with changes" if git("status", "--porcelain") else "")
    files = {name: (ROOT / name).read_bytes() for name in FILES}
    files |= {f"dist/{Path(wheel).name}": Path(wheel).read_bytes(), "COMMIT": commit.encode()}
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:xz") as tar:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            tar.addfile(entry, io.BytesIO(data))
    code = [CODE.replace("{files}", base64.encodebytes(packed.getvalue()).decode().strip()).replace("{what}", what), REPORT]
    cells = [{"cell_type": "markdown", "metadata": {}, "source": INTRO}] + [
        {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": source} for source in code
    ]
    kernel = {"display_name": "Python 3", "language": "python", "name": "python3"}
    book = {"cells": cells, "metadata": {"kernelspec": kernel, "language_info": {"name": "python"}, "accelerator": "GPU"}, "nbformat": 4, "nbformat_minor": 5}
    for number, cell in enumerate(cells):
        cell["id"] = f"cell-{number}"
    Path(out).write_text(json.dumps(book, indent=1))
    print(f"{out}: {Path(out).stat().st_size // 1000} KB, from commit {commit}")


if __name__ == "__main__":
    main(*sys.argv[1:])
