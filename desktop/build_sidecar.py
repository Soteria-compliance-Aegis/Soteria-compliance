"""Build the FastAPI backend into a Tauri sidecar binary.

    .venv/Scripts/python.exe desktop/build_sidecar.py

Runs PyInstaller against ``desktop/sidecar.py``, bundles the built ``dist``
folder, then copies the executable to the name Tauri requires:
``src-tauri/binaries/soteria-server-<target-triple>[.exe]``. Run ``npm run
build`` first so the bundled UI is current.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
WORK = DESKTOP / ".build"
DIST = ROOT / "dist"
BINARIES = ROOT / "src-tauri" / "binaries"


def host_triple() -> str:
    """Ask rustc for the host triple Tauri uses in sidecar filenames."""
    try:
        output = subprocess.run(
            ["rustc", "-vV"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(
            "rustc was not found. Install the Rust toolchain from https://rustup.rs "
            "before building the desktop sidecar."
        ) from exc
    for line in output.splitlines():
        if line.startswith("host:"):
            return line.split(":", 1)[1].strip()
    raise SystemExit("Could not determine the Rust host triple from `rustc -vV`.")


def main() -> int:
    if not (DIST / "index.html").is_file():
        raise SystemExit("dist/index.html is missing. Run `npm run build` first.")
    triple = host_triple()

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "soteria-server",
        "--distpath",
        str(WORK / "dist"),
        "--workpath",
        str(WORK / "work"),
        "--specpath",
        str(WORK),
        "--add-data",
        f"{DIST}{os.pathsep}dist",
        "--collect-submodules",
        "uvicorn",
        "--collect-submodules",
        "fastapi",
        "--collect-submodules",
        "groq",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        str(DESKTOP / "sidecar.py"),
    ]
    print("[desktop] " + " ".join(command))
    subprocess.run(command, cwd=ROOT, check=True)

    suffix = ".exe" if os.name == "nt" else ""
    built = WORK / "dist" / f"soteria-server{suffix}"
    if not built.is_file():
        raise SystemExit(f"PyInstaller did not produce {built}")

    BINARIES.mkdir(parents=True, exist_ok=True)
    target = BINARIES / f"soteria-server-{triple}{suffix}"
    shutil.copy2(built, target)
    print(f"[desktop] sidecar ready: {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
