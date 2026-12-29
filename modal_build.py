"""Proves the cache and the engine from scratch on Modal, and runs the model:

    modal run --env claude modal_build.py

The exit status is 0 only if every step of verify.sh gives the expected result.
"""

import pathlib
import subprocess
import sys

import modal

BAZEL = "https://releases.bazel.build/9.3.1/release/bazel-9.3.1-linux-x86_64"
BAZEL_SHA256 = "7f775b54bbec487efaf0f49ccda1d2ed02cd34f582edfdd6aeeec76e39ef585c"
RATTLE = (
    "https://github.com/rattle-school/rattle-toolchain/releases/download/3237c14-1/"
    "rattle-3237c14-linux-x86_64.tar.gz"
)
RATTLE_SHA256 = "f7617c3ebba78de26fa8404bbdf28a98fce983dd30350ae16591f0786d5bc47f"
# The model is by Andrej Karpathy, with an MIT license.
MODEL = "https://huggingface.co/karpathy/tinyllamas/resolve/0bd21da7698eaf29a0d7de3992de8a46ef624add/stories260K"
MODEL_SHA256 = {
    "stories260K.bin": "b0a507e7ad0f626624f17112325e66691f9076d622e1d3274d103d00299f2696",
    "tok512.bin": "037cb335abb25d1fa9e8ecae30ed2a3a8ace9302862ebcdc05d51a6bbb10c312",
}
# The chat model is by Hugging Face, with an Apache 2.0 license.
CHAT = (
    "https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/resolve/"
    "12fd25f77366fa6b3b4b768ec3050bf629380bac"
)
CHAT_SHA256 = {
    "model.safetensors": "5af571cbf074e6d21a03528d2330792e532ca608f24ac70a143f6b369968ab8c",
    "tokenizer.json": "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
    "config.json": "8eb740e8bbe4cff95ea7b4588d17a2432deb16e8075bc5828ff7ba9be94d982a",
}
PROJECT = "/work/kvproof"

# Each download has a pinned SHA-256, and a wrong one stops the build of the image.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("gcc", "libc6-dev", "git", "curl", "python3")
    .run_commands(
        f"curl -fLo /tmp/bazel {BAZEL}",
        f"echo '{BAZEL_SHA256}  /tmp/bazel' | sha256sum -c -",
        "install /tmp/bazel /usr/local/bin/bazel && rm /tmp/bazel",
        f"curl -fL --retry 3 -o /tmp/rattle.tar.gz {RATTLE}",
        f"echo '{RATTLE_SHA256}  /tmp/rattle.tar.gz' | sha256sum -c -",
        "mkdir /opt/rattle && tar -xzf /tmp/rattle.tar.gz -C /opt/rattle --strip-components=1",
        "rm /tmp/rattle.tar.gz",
        "mkdir /opt/model /opt/smol",
    )
    .run_commands(
        *(
            f"curl -fL --retry 3 -o /opt/model/{name} {MODEL}/{name} && echo '{sha256}  /opt/model/{name}' | sha256sum -c -"
            for name, sha256 in MODEL_SHA256.items()
        )
    )
    .run_commands(
        *(
            f"curl -fL --retry 3 -o /opt/smol/{name} {CHAT}/{name} && echo '{sha256}  /opt/smol/{name}' | sha256sum -c -"
            for name, sha256 in CHAT_SHA256.items()
        )
    )
    .add_local_dir(
        pathlib.Path(__file__).parent,
        PROJECT,
        ignore=["bazel-*", ".git", "**/.env*", "**/__pycache__"],
    )
)

app = modal.App("kvproof-verify", image=image)


@app.function(cpu=12, memory=32768, timeout=3600, single_use_containers=True)
def verify() -> int:
    return subprocess.run(["bash", "verify.sh"], cwd=PROJECT, stderr=subprocess.STDOUT).returncode


@app.local_entrypoint()
def main():
    status = verify.remote()
    print(f"verify.sh exited with {status}")
    sys.exit(status)
