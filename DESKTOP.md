# Soteria desktop app (Tauri + Python sidecar)

The desktop build wraps the existing product in a native window: the React
workspace is served by the bundled FastAPI process, and Tauri starts that
process, waits for `/api/health`, then opens `http://127.0.0.1:8765`.

```
Tauri window ──► http://127.0.0.1:8765 ──► FastAPI (sidecar, 127.0.0.1 only)
                                              ├── /api/*      audit engine
                                              └── /*          dist/ workspace
Tauri shell (Rust) ── spawns ──► soteria-server-<triple>.exe (PyInstaller)
```

Single origin means no CORS changes and no API base URL in the frontend. The
engine binds loopback only, so Windows Firewall never prompts.

## What lives where

| Path | Purpose | Committed? |
| --- | --- | --- |
| `src-tauri/` | Rust shell, Tauri config, capabilities | yes (except `target/`, `binaries/`, `gen/`) |
| `desktop/sidecar.py` | frozen entry point that runs uvicorn | yes |
| `desktop/build_sidecar.py` | PyInstaller build + sidecar naming | yes |
| `desktop/requirements-desktop.txt` | build-only dependency | yes |
| `src-tauri/binaries/` | generated sidecar executable | no |
| `src-tauri/target/` | generated Rust build | no |

## Prerequisites (each machine, one time)

1. **Node 20+** and **Python 3.11+** (the repo already uses both).
2. **Rust** with the MSVC toolchain on Windows:
   - Windows: install *Visual Studio Build Tools → Desktop development with C++*,
     then `winget install Rustlang.Rustup` (or <https://rustup.rs>).
   - macOS: `xcode-select --install`, then rustup.
   - Linux: `sudo apt install libwebkit2gtk-4.1-dev build-essential`, then rustup.
   Confirm with `rustc -vV`.
3. Windows 10/11 ships WebView2; older machines need the Evergreen runtime.

## One-time project setup

```sh
# JS dependencies, plus the Tauri CLI used by the npm scripts
npm install
npm install -D @tauri-apps/cli@^2

# Python runtime + the build-only packager
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m pip install -r desktop/requirements-desktop.txt

# Generate every icon size from the existing favicon
npm run desktop:icon
```

`desktop:icon` writes `src-tauri/icons/*`; those files are committed so a
teammate can build without re-running it after a favicon change.

## Run the desktop app (development)

```sh
npm run build                 # refreshes dist/ that the sidecar serves
npm run desktop:sidecar       # builds src-tauri/binaries/soteria-server-<triple>
npm run desktop:dev           # cargo build + open the native window
```

`npm run desktop:dev` reuses a healthy engine already listening on port 8765
(useful if you are running `python server.py --port 8765` separately).
Rebuild the sidecar after Python changes; the Rust shell does not need a
rebuild for frontend or backend edits.

If `python` is not the project venv on your PATH, point the build at it
explicitly:

```sh
.venv/Scripts/python.exe desktop/build_sidecar.py
```

## Build installers

```sh
npm run desktop:build
```

This runs `vite build`, rebuilds the sidecar for the host triple, then
`tauri build`. Output:

- Windows: `src-tauri/target/release/bundle/nsis/Soteria_0.1.0_x64-setup.exe`
- macOS: `.../bundle/dmg/Soteria_0.1.0_<arch>.dmg`
- Linux: `.../bundle/deb/*.deb` and `.../bundle/appimage/*.AppImage`

Installers are per-OS: build Windows on Windows, macOS on macOS. Unsigned
builds trigger SmartScreen/Gatekeeper warnings; both co-founders can use
`tauri dev` or a local build without certificates. Add signing only when you
hand installers to someone outside the team.

## Secrets and local state

The desktop engine runs in **development mode** (no `AEGIS_ENV=prod`), so it is
a single-user local app. Do **not** set `AEGIS_ENV=prod` in the desktop app:
prod mode requires a bearer key that the window does not send.

`GROQ_API_KEY` is read from the working directory, which the shell sets to the
per-user app-data folder:

- Windows: `%APPDATA%\ai.soteria.desktop\.env`
- macOS: `~/Library/Application Support/ai.soteria.desktop/.env`
- Linux: `~/.local/share/ai.soteria.desktop/.env`

Create it once per machine:

```sh
GROQ_API_KEY=gsk_...
```

Local audit data is `aegis.db` in the same folder, so it never lands in the git
working tree and survives app updates.

## Keeping two machines in sync with the main repo

The desktop setup is normal source: pull, reinstall, rebuild.

```sh
git pull
npm install
.venv/Scripts/python.exe -m pip install -r requirements.txt
npm run build
npm run desktop:sidecar
npm run desktop:dev
```

Rules that keep this painless:

- Commit `src-tauri/` config and `desktop/` scripts; never commit
  `src-tauri/binaries/`, `src-tauri/target/`, `desktop/.build/`, `dist/`.
- `.env` stays untracked. Share keys out of band, not through git.
- Bump `version` in **both** `package.json` and `src-tauri/tauri.conf.json`
  when you cut a build; the installer filename uses it.
- Pull requests touch either the shell (`src-tauri/`) or the engine, not both,
  so the sidecar rebuild stays a one-command step.

Automatic in-app updates (Tauri updater + signed release artifacts) are a
separate piece of work; until then, `git pull` + `npm run desktop:build` is the
update path.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| "Soteria could not start" dialog | Port 8765 is held by another app. Quit it, or change `PORT` in `src-tauri/src/main.rs` (keep it in sync with nothing else — the window uses the same constant). |
| Window shows "workspace has not been built" | `dist/index.html` missing. Run `npm run build`, rebuild the sidecar. |
| Audits fail with a key error | Add `GROQ_API_KEY` to the app-data `.env` shown above, then relaunch. |
| `rustc was not found` from `desktop:sidecar` | Rust is installed but not on PATH, or setup step 2 was skipped. |
| Sidecar exits immediately | Run the built binary from a terminal to see its log, or start `python desktop/sidecar.py` with `AEGIS_PORT=8765`. |
| `tauri dev` rebuild loops | Vite is not running as a dev server by design; this shell loads the loopback origin. Change the sidecar to a dev server only if you also change how the window URL is chosen. |
