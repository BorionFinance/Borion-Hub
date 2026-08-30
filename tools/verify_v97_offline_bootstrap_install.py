#!/usr/bin/env python3
"""Prove the bootstrap can install rarfile into an isolated venv without network."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "PREPARE_AND_VERIFY.py"


def main() -> int:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    required = [
        '"--no-index"',
        '"--find-links"',
        "WHEEL_SHA256",
        "hashlib.sha256(WHEEL.read_bytes()).hexdigest()",
    ]
    missing = [marker for marker in required if marker not in source]
    if missing:
        raise SystemExit(f"FAIL — offline bootstrap invariant missing: {missing}")

    with tempfile.TemporaryDirectory(prefix="borion-v97-") as temp:
        venv = Path(temp) / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, timeout=60)
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        env = os.environ.copy()
        env.update(
            {
                "PIP_NO_INDEX": "1",
                "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                "http_proxy": "http://127.0.0.1:1",
                "https_proxy": "http://127.0.0.1:1",
                "HTTP_PROXY": "http://127.0.0.1:1",
                "HTTPS_PROXY": "http://127.0.0.1:1",
            }
        )
        installed = subprocess.run(
            [str(python), str(BOOTSTRAP), "--install"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if installed.returncode != 0:
            raise SystemExit("FAIL — isolated offline bootstrap failed:\n" + installed.stdout + installed.stderr)
        version = subprocess.run(
            [str(python), "-c", "import importlib.metadata; print(importlib.metadata.version('rarfile'))"],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        ).stdout.strip()
        if version != "4.5":
            raise SystemExit(f"FAIL — offline bootstrap installed rarfile {version}, expected 4.5")

    print("OK — V97 isolated bootstrap installed rarfile 4.5 from the vendored wheel with network disabled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
