"""Proves kvproof from scratch on Modal:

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
