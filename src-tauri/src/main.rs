#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    net::{SocketAddr, TcpListener, TcpStream},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};

use tauri::{
    Manager,
    WebviewUrl,
    WebviewWindowBuilder,
};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};
use url::Url;

struct DesktopProcesses {
    structurarag: Mutex<Option<CommandChild>>,
    legacy_formatter: Mutex<Option<Child>>,
}

fn allocate_loopback_port() -> Result<u16, Box<dyn std::error::Error>> {
    let listener = TcpListener::bind(("127.0.0.1", 0))?;
    Ok(listener.local_addr()?.port())
}

fn wait_for_backend(port: u16, timeout: Duration) -> bool {
    let address: SocketAddr = format!("127.0.0.1:{port}")
        .parse()
        .expect("loopback socket address must be valid");
    let deadline = Instant::now() + timeout;

    while Instant::now() < deadline {
        if TcpStream::connect_timeout(&address, Duration::from_millis(300)).is_ok() {
            return true;
        }
        thread::sleep(Duration::from_millis(150));
    }
    false
}

fn resolve_legacy_formatter<R: tauri::Runtime>(
    app: &tauri::App<R>,
) -> Option<PathBuf> {
    if let Some(path) = std::env::var_os("STRUCTURARAG_LEGACY_FORMATTER_EXE") {
        let candidate = PathBuf::from(path);
        if candidate.is_file() {
            return Some(candidate);
        }
    }

    if let Ok(resource_dir) = app.path().resource_dir() {
        let bundled = resource_dir.join("legacy").join("DocumentFormatterV1.exe");
        if bundled.is_file() {
            return Some(bundled);
        }
    }

    let development_copy = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap_or_else(|| std::path::Path::new("."))
        .join("desktop")
        .join("vendor")
        .join("DocumentFormatterV1.exe");

    development_copy.is_file().then_some(development_copy)
}

fn spawn_legacy_formatter(
    executable: &PathBuf,
    port: u16,
) -> Result<Child, Box<dyn std::error::Error>> {
    let mut command = Command::new(executable);
    command
        .arg("--port")
        .arg(port.to_string())
        .arg("--no-browser")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }

    Ok(command.spawn()?)
}

fn stop_processes(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<DesktopProcesses>() {
        if let Ok(mut child) = state.structurarag.lock() {
            if let Some(mut process) = child.take() {
                let _ = process.kill();
            }
        }

        if let Ok(mut child) = state.legacy_formatter.lock() {
            if let Some(mut process) = child.take() {
                #[cfg(windows)]
                {
                    let pid = process.id().to_string();
                    let mut taskkill = Command::new("taskkill");
                    taskkill
                        .args(["/PID", &pid, "/T", "/F"])
                        .stdin(Stdio::null())
                        .stdout(Stdio::null())
                        .stderr(Stdio::null());
                    use std::os::windows::process::CommandExt;
                    taskkill.creation_flags(0x08000000);
                    let _ = taskkill.status();
                }
                #[cfg(not(windows))]
                {
                    let _ = process.kill();
                }
                let _ = process.wait();
            }
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            let data_dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data_dir)?;

            // Start the StructuraRAG FastAPI backend as a bundled PyInstaller
            // sidecar. The sidecar reuses the same executable for isolated CLI
            // conversion workers, so users do not need a Python installation.
            let structurarag_port = allocate_loopback_port()?;
            let args = vec![
                "--desktop-server".to_string(),
                "--host".to_string(),
                "127.0.0.1".to_string(),
                "--port".to_string(),
                structurarag_port.to_string(),
                "--data-dir".to_string(),
                data_dir.to_string_lossy().into_owned(),
            ];

            let (mut events, structurarag_child) = app
                .shell()
                .sidecar("structurarag-backend")?
                .args(args)
                .env("STRUCTURARAG_DESKTOP_RUNTIME", "1")
                .env("STRUCTURARAG_WEB_DATA_DIR", data_dir.to_string_lossy().into_owned())
                .set_process_group(true)
                .kill_on_drop(true)
                .spawn()?;

            app.manage(DesktopProcesses {
                structurarag: Mutex::new(Some(structurarag_child)),
                legacy_formatter: Mutex::new(None),
            });

            tauri::async_runtime::spawn(async move {
                while let Some(event) = events.recv().await {
                    match event {
                        CommandEvent::Stdout(line) => {
                            eprintln!("[StructuraRAG] {}", String::from_utf8_lossy(&line).trim());
                        }
                        CommandEvent::Stderr(line) => {
                            eprintln!("[StructuraRAG backend] {}", String::from_utf8_lossy(&line).trim());
                        }
                        CommandEvent::Error(error) => {
                            eprintln!("[StructuraRAG backend error] {error}");
                        }
                        CommandEvent::Terminated(payload) => {
                            eprintln!("[StructuraRAG backend exited] {payload:?}");
                            break;
                        }
                        _ => {}
                    }
                }
            });

            if !wait_for_backend(structurarag_port, Duration::from_secs(40)) {
                stop_processes(app.handle());
                return Err(std::io::Error::new(
                    std::io::ErrorKind::TimedOut,
                    "Backend StructuraRAG tidak siap dalam 40 detik.",
                )
                .into());
            }

            let structurarag_url =
                Url::parse(&format!("http://127.0.0.1:{structurarag_port}/"))?;
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(structurarag_url))
                .title("StructuraRAG Desktop")
                .inner_size(1440.0, 940.0)
                .min_inner_size(1024.0, 680.0)
                .resizable(true)
                .build()?;

            // The user's original V1 executable is optional because a binary
            // attachment is not stored in this Git repository. When supplied
            // at build time, the original application remains intact and runs
            // as its own local document-formatting window.
            if let Some(legacy_exe) = resolve_legacy_formatter(app) {
                match allocate_loopback_port()
                    .and_then(|port| {
                        let child = spawn_legacy_formatter(&legacy_exe, port)?;
                        Ok((port, child))
                    }) {
                    Ok((port, child)) => {
                        app.state::<DesktopProcesses>()
                            .legacy_formatter
                            .lock()
                            .map_err(|_| std::io::Error::other("Legacy process lock poisoned"))?
                            .replace(child);

                        if wait_for_backend(port, Duration::from_secs(45)) {
                            let url = Url::parse(&format!("http://127.0.0.1:{port}/"))?;
                            WebviewWindowBuilder::new(app, "formatter", WebviewUrl::External(url))
                                .title("Document Formatter V1")
                                .inner_size(1440.0, 940.0)
                                .min_inner_size(1024.0, 680.0)
                                .resizable(true)
                                .build()?;
                        } else {
                            eprintln!("Document Formatter V1 tidak siap dalam 45 detik.");
                        }
                    }
                    Err(error) => {
                        eprintln!("Document Formatter V1 tidak dapat dimulai: {error}");
                    }
                }
            } else {
                eprintln!(
                    "Document Formatter V1 tidak disertakan. Letakkan file pada \
                     desktop/vendor/DocumentFormatterV1.exe sebelum build untuk \
                     mengaktifkan jendela formatter kedua."
                );
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Gagal membangun StructuraRAG Desktop");

    app.run(|handle, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            stop_processes(handle);
        }
    });
}
