"""Frozen entry point for the Soteria desktop sidecar.

Tauri launches the PyInstaller build of this file with ``AEGIS_DB`` pointing at
the per-user app-data folder and ``AEGIS_PORT`` set to the loopback port the
shell waits on. The bundled ``dist`` directory is served by ``server.py``, so
the window and the API share one origin.
"""

from __future__ import annotations

import os
import sys

import uvicorn

import server


def main() -> int:
    port = int(os.getenv("AEGIS_PORT") or "8765")
    if not os.getenv("GROQ_API_KEY"):
        print(
            "[desktop] GROQ_API_KEY is not set; audits will fail until it is added "
            "to the app-data .env file.",
            file=sys.stderr,
        )
    uvicorn.run(server.app, host="127.0.0.1", port=port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
