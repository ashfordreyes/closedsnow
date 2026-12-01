// Hides the console window on Windows release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
use tauri_plugin_shell::process::CommandChild;
use tauri_plugin_shell::ShellExt;

/// How long the backend gets to answer `/healthz`. A frozen one-file build unpacks itself
/// and imports numpy and friends on first launch, which is slow on a cold disk.
const STARTUP_TIMEOUT: Duration = Duration::from_secs(90);

/// The running backend, kept so it can be stopped when the app exits.
struct Backend(Mutex<Option<CommandChild>>);

/// Ask the OS for an unused loopback port. The listener is dropped before the backend
/// binds it; another process could in theory take it in between, in which case startup
/// times out and the user sees the error dialog.
fn free_port() -> std::io::Result<u16> {
    Ok(TcpListener::bind(("127.0.0.1", 0))?.local_addr()?.port())
}

/// One plain HTTP/1.0 round trip to `/healthz`, so this crate needs no HTTP client.
fn healthy(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    if stream
        .write_all(b"GET /healthz HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut response = Vec::new();
    let _ = stream.read_to_end(&mut response);
    let head = String::from_utf8_lossy(&response);
    head.starts_with("HTTP/1.") && head.lines().next().is_some_and(|line| line.contains(" 200"))
}

fn wait_until_healthy(port: u16) -> bool {
    let deadline = Instant::now() + STARTUP_TIMEOUT;
    while Instant::now() < deadline {
        if healthy(port) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    false
}

fn fail(app: &tauri::AppHandle, message: &str) {
    app.dialog()
        .message(message)
        .title("Tropopoint could not start")
        .kind(MessageDialogKind::Error)
        .blocking_show();
    app.exit(1);
}

/// Start the bundled backend (or adopt one a developer started by hand), wait for it, then
/// open the window. Runs off the main thread so the event loop stays responsive.
fn launch(app: tauri::AppHandle) {
    // `TROPOPOINT_DEV_PORT=8000 npm run tauri dev` skips the sidecar so the backend can be
    // run from source with `python desktop_entry.py`.
    let dev_port = std::env::var("TROPOPOINT_DEV_PORT").ok().and_then(|value| value.parse::<u16>().ok());

    let port = match dev_port {
        Some(port) => port,
        None => {
            let port = match free_port() {
                Ok(port) => port,
                Err(error) => return fail(&app, &format!("No local network port is available: {error}")),
            };
            let cache = app
                .path()
                .app_cache_dir()
                .map(|dir| dir.join("radar-cache"))
                .unwrap_or_else(|_| std::env::temp_dir().join("tropopoint-radar-cache"));
            let command = match app.shell().sidecar("tropopoint-api") {
                Ok(command) => command,
                Err(error) => return fail(&app, &format!("The radar backend is missing from this install: {error}")),
            };
            let spawned = command
                .env("TROPOPOINT_PORT", port.to_string())
                .env("TROPOPOINT_EXIT_ON_STDIN_CLOSE", "1")
                .env("RADAR_LOCAL_CACHE", cache.to_string_lossy().to_string())
                .spawn();
            match spawned {
                // The receiver must stay alive or the child's output pipe closes; nothing
                // reads it, and the backend logs only warnings.
                Ok((mut events, child)) => {
                    *app.state::<Backend>().0.lock().unwrap() = Some(child);
                    tauri::async_runtime::spawn(async move { while events.recv().await.is_some() {} });
                }
                Err(error) => return fail(&app, &format!("The radar backend could not be started: {error}")),
            }
            port
        }
    };

    if !wait_until_healthy(port) {
        return fail(&app, "The radar backend did not start in time. Quit and try again; if it keeps happening, check that security software is not blocking Tropopoint.");
    }

    let injected = format!("window.__TROPOPOINT_API__ = \"http://127.0.0.1:{port}\";");
    let window = WebviewWindowBuilder::new(&app, "main", WebviewUrl::App("index.html".into()))
        .title("Tropopoint")
        .inner_size(1280.0, 800.0)
        .min_inner_size(900.0, 600.0)
        .initialization_script(&injected)
        .build();
    if let Err(error) = window {
        fail(&app, &format!("The window could not be opened: {error}"));
    }
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(Backend(Mutex::new(None)))
        .setup(|app| {
            let handle = app.handle().clone();
            std::thread::spawn(move || launch(handle));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the Tropopoint app");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(child) = handle.state::<Backend>().0.lock().unwrap().take() {
                let _ = child.kill();
            }
        }
    });
}
