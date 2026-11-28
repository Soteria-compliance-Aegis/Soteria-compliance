//! Soteria desktop shell.
//!
//! Starts the bundled FastAPI sidecar on loopback, waits for `/api/health`,
//! then opens the workspace window at that same origin. Serving the UI from the
//! Python process keeps the app single-origin: no CORS, no API base rewrites.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

const PORT: u16 = 8765;
const HEALTH_PATH: &str = "/api/health";
const STARTUP_TIMEOUT: Duration = Duration::from_secs(45);

/// The sidecar child, kept so it can be stopped when the window closes.
#[derive(Default)]
struct Backend(std::sync::Mutex<Option<CommandChild>>);

/// True when our API answers on the loopback health route.
///
/// The check goes through HTTP instead of a bare TCP connect so a port held by
/// an unrelated service is not mistaken for a ready backend.
fn backend_ready() -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], PORT));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(800)));
    let request = format!("GET {HEALTH_PATH} HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut body = String::new();
    stream.read_to_string(&mut body).is_ok() && body.starts_with("HTTP/1.1 200")
}

/// Wait for the sidecar, then open the workspace window on the main thread.
fn launch(app: tauri::AppHandle) {
    let deadline = Instant::now() + STARTUP_TIMEOUT;
    while Instant::now() < deadline {
        if backend_ready() {
            break;
        }
        std::thread::sleep(Duration::from_millis(250));
    }

    if !backend_ready() {
        app.dialog()
            .message(format!(
                "Soteria's local engine did not start on 127.0.0.1:{PORT}.\n\n\
                 Check that no other app is using that port, then relaunch. \
                 Engine logs are printed by the desktop process."
            ))
            .title("Soteria could not start")
            .blocking_show();
        app.exit(1);
        return;
    }

    let url = format!("http://127.0.0.1:{PORT}");
    let window_app = app.clone();
    let _ = app.run_on_main_thread(move || {
        let parsed = url
            .parse::<tauri::Url>()
            .expect("loopback origin is a valid URL");
        if let Err(error) = WebviewWindowBuilder::new(&window_app, "main", WebviewUrl::External(parsed))
            .title("Soteria")
            .inner_size(1440.0, 960.0)
            .min_inner_size(1024.0, 700.0)
            .build()
        {
            eprintln!("failed to open the Soteria window: {error}");
        }
    });
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(Backend(Mutex::new(None)))
        .setup(|app| {
            let handle = app.handle().clone();

            // Reuse an engine that is already running (a developer's `python
            // server.py --port 8765`) instead of spawning a second one.
            if backend_ready() {
                launch(handle);
                return Ok(());
            }

            let data_dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data_dir)?;
            let db_path = data_dir.join("aegis.db");

            // `.env` is read from the working directory, so the engine runs in
            // the per-user app-data folder and picks up GROQ_API_KEY from there.
            let command = app
                .shell()
                .sidecar("soteria-server")?
                .current_dir(data_dir)
                .env("AEGIS_DB", db_path.to_string_lossy().to_string())
                .env("AEGIS_PORT", PORT.to_string());

            let (mut events, child) = command.spawn()?;
            app.state::<Backend>()
                .0
                .lock()
                .expect("backend mutex poisoned")
                .replace(child);

            // Drain the sidecar's stdout/stderr; the pipe would otherwise fill.
            tauri::async_runtime::spawn(async move {
                while let Some(event) = events.recv().await {
                    match event {
                        CommandEvent::Stdout(line) | CommandEvent::Stderr(line) => {
                            print!("{}", String::from_utf8_lossy(&line));
                        }
                        CommandEvent::Terminated(payload) => {
                            eprintln!(
                                "Soteria engine exited (code {:?})",
                                payload.code
                            );
                        }
                        _ => {}
                    }
                }
            });

            std::thread::spawn(move || launch(handle));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the Soteria desktop app")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                if let Some(child) = app
                    .state::<Backend>()
                    .0
                    .lock()
                    .expect("backend mutex poisoned")
                    .take()
                {
                    let _ = child.kill();
                }
            }
        });
}
