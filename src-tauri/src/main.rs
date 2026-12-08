#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    net::{TcpListener, TcpStream},
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};

use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Manager,
    WebviewUrl,
    WebviewWindowBuilder,
};
use tauri_plugin_shell::{
    process::{CommandChild, CommandEvent},
    ShellExt,
};
use url::Url;

struct BackendProcess(Mutex<Option<CommandChild>>);

fn allocate_loopback_port() -> Result<u16, Box<dyn std::error::Error>> {
    let listener = TcpListener::bind(("127.0.0.1", 0))?;
    Ok(listener.local_addr()?.port())
}

fn wait_for_backend(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if TcpStream::connect_timeout(
            &"127.0.0.1:".to_string().add(&port.to_string()).parse().unwrap(),
            Duration::from_millis(250),
        )
        .is_ok()
        {
            return true;
        }
        thread::sleep(Duration::from_millis(150));
    }
    false
}

fn stop_backend(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<BackendProcess>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
            }
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .setup(|app| {
            let port = allocate_loopback_port()?;
            let data_dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data_dir)?;

            let args = vec![
                "--desktop-server".to_string(),
                "--host".to_string(),
                "127.0.0.1".to_string(),
                "--port".to_string(),
                port.to_string(),
                "--data-dir".to_string(),
                data_dir.to_string_lossy().into_owned(),
            ];

            let (mut events, child) = app
                .shell()
                .sidecar("structurarag-backend")?
                .args(args)
                .env("STRUCTURARAG_DESKTOP_RUNTIME", "1")
                .env("STRUCTURARAG_WEB_DATA_DIR", data_dir.to_string_lossy().into_owned())
                .spawn()?;

            app.manage(BackendProcess(Mutex::new(Some(child))));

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

            if !wait_for_backend(port, Duration::from_secs(35)) {
                stop_backend(app.handle());
                return Err("Backend StructuraRAG tidak siap dalam 35 detik.".into());
            }

            let url = Url::parse(&format!("http://127.0.0.1:{port}/"))?;
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
                .title("StructuraRAG Desktop")
                .inner_size(1440.0, 940.0)
                .min_inner_size(1024.0, 680.0)
                .resizable(true)
                .build()?;

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Gagal membangun StructuraRAG Desktop");

    app.run(|handle, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            stop_backend(handle);
        }
    });
}
