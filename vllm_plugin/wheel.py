"""Makes the package for vLLM from the adapter and the proved program: `wheel.py PLUG FOLDER`.

A wheel is a zip file with a few lists in it. This file writes them itself, so it needs no other tool.
"""

import base64
import hashlib
import re
import stat
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE / "src"))
from notattle_vllm import VLLM, __version__ as VERSION  # noqa: E402

TAG = "py3-none-manylinux2014_x86_64"
SOURCE = "https://github.com/notattle/notattle"


def page() -> str:
    """The README, for the page of the package on PyPI. There, the links need the whole address."""
    return re.sub(r"\]\((?!https?:|#)", f"]({SOURCE}/blob/v{VERSION}/", (HERE.parent / "README.md").read_text(encoding="utf-8"))


def main(plug: str, folder: str) -> None:
    info = f"notattle_vllm-{VERSION}.dist-info"
    files = {f"notattle_vllm/{path.name}": path.read_bytes() for path in sorted(HERE.glob("src/notattle_vllm/*.py"))}
    files["notattle_vllm/plug"] = Path(plug).read_bytes()
    files[f"{info}/METADATA"] = (
        f"Metadata-Version: 2.4\nName: notattle-vllm\nVersion: {VERSION}\n"
        "Summary: A block manager for vLLM, proved in Rattle to keep each user's saved context private\n"
        f"Project-URL: Source, {SOURCE}\nProject-URL: Changes, {SOURCE}/blob/main/CHANGELOG.md\n"
        "License-Expression: Apache-2.0\nLicense-File: LICENSE\n"
        "Classifier: Development Status :: 3 - Alpha\nClassifier: Operating System :: POSIX :: Linux\n"
        f"Requires-Python: >=3.11\nRequires-Dist: vllm=={VLLM}\n"
        # For two vLLM processes that share the work.
        "Provides-Extra: transfer\nRequires-Dist: nixl==1.5.2; extra == 'transfer'\n"
        f"Description-Content-Type: text/markdown\n\n{page()}"
    ).encode()
    files[f"{info}/WHEEL"] = f"Wheel-Version: 1.0\nGenerator: notattle\nRoot-Is-Purelib: false\nTag: {TAG}\n".encode()
    files[f"{info}/entry_points.txt"] = b"[vllm.general_plugins]\nnotattle = notattle_vllm:load\n"
    files[f"{info}/licenses/LICENSE"] = (HERE.parent / "LICENSE").read_bytes()
    record = "".join(
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}\n"
        for name, data in files.items()
    )
    files[f"{info}/RECORD"] = (record + f"{info}/RECORD,,\n").encode()
    Path(folder).mkdir(parents=True, exist_ok=True)
    out = Path(folder) / f"notattle_vllm-{VERSION}-{TAG}.whl"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as wheel:
        for name, data in files.items():
            # A fixed date, so the same files always give the same wheel.
            entry = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            # pip gives a program the right to run only if the entry also says that it is an ordinary file.
            entry.external_attr = (stat.S_IFREG | (0o755 if name.endswith("/plug") else 0o644)) << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            wheel.writestr(entry, data)
    print(out)


if __name__ == "__main__":
    main(*sys.argv[1:])
