//! Casca do aplicativo: inicia o motor Python local (sidecar), entrega porta + token a tela e o encerra ao sair.
//!
//! - Release: executa `Tqs2EtabsEngine.exe` ao lado do executavel (ou em `engine/`).
//! - Dev (`pnpm tauri dev`): executa `python -m engine.main` na raiz do repositorio
//!   (interpretador em `TQS2ETABS_PYTHON`, senao `python`; PYTHONPATH inclui `src/`).

use std::io::{BufRead, BufReader};
use std::net::TcpListener;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

use serde::Serialize;
use tauri::{Manager, RunEvent, State};

#[derive(Clone, Serialize)]
struct EngineInfo {
    port: u16,
    token: String,
}

struct Engine {
    info: EngineInfo,
    child: Mutex<Option<Child>>,
}

fn free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(8765)
}

fn make_token() -> String {
    let t = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let p = std::process::id() as u128;
    format!("{:032x}", t.wrapping_mul(6364136223846793005).wrapping_add(p << 64 | p))
}

fn engine_command() -> Command {
    let exe_dir = std::env::current_exe().ok().and_then(|p| p.parent().map(PathBuf::from)).unwrap_or_default();
    for cand in [
        exe_dir.join("Tqs2EtabsEngine.exe"),
        exe_dir.join("engine").join("Tqs2EtabsEngine.exe"),
        exe_dir.join("resources").join("engine").join("Tqs2EtabsEngine.exe"),
    ] {
        if cand.is_file() {
            return Command::new(cand);
        }
    }
    // dev: raiz do repositorio = dois niveis acima de src-tauri
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let python = std::env::var("TQS2ETABS_PYTHON").unwrap_or_else(|_| "python".into());
    let mut c = Command::new(python);
    c.current_dir(&repo).args(["-X", "utf8", "-m", "engine.main"]);
    // em dev o nucleo roda a partir de src/ (nao instalado)
    let src = repo.join("src");
    let pythonpath = match std::env::var("PYTHONPATH") {
        Ok(p) if !p.is_empty() => format!("{};{}", src.display(), p),
        _ => src.display().to_string(),
    };
    c.env("PYTHONPATH", pythonpath);
    c
}

fn spawn_engine(info: &EngineInfo) -> Option<Child> {
    let mut cmd = engine_command();
    cmd.args(["--port", &info.port.to_string(), "--token", &info.token, "--parent-pid", &std::process::id().to_string()])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    match cmd.spawn() {
        Ok(mut child) => {
            if let Some(out) = child.stdout.take() {
                std::thread::spawn(move || {
                    for line in BufReader::new(out).lines().map_while(Result::ok) {
                        println!("[Tqs2EtabsEngine] {line}");
                    }
                });
            }
            Some(child)
        }
        Err(e) => {
            eprintln!("Falha ao iniciar o motor: {e}");
            None
        }
    }
}

#[tauri::command]
fn engine_info(engine: State<'_, Engine>) -> EngineInfo {
    engine.info.clone()
}

/// Reinicia o motor se o processo tiver morrido (a tela chama quando perde a conexao).
#[tauri::command]
fn engine_restart(engine: State<'_, Engine>) -> EngineInfo {
    let mut guard = engine.child.lock().unwrap();
    let dead = match guard.as_mut() {
        Some(c) => matches!(c.try_wait(), Ok(Some(_)) | Err(_)),
        None => true,
    };
    if dead {
        *guard = spawn_engine(&engine.info);
    }
    engine.info.clone()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let info = EngineInfo { port: free_port(), token: make_token() };
    let child = spawn_engine(&info);
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .manage(Engine { info, child: Mutex::new(child) })
        .invoke_handler(tauri::generate_handler![engine_info, engine_restart])
        .build(tauri::generate_context!())
        .expect("erro ao iniciar o aplicativo")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                if let Some(mut c) = app.state::<Engine>().child.lock().unwrap().take() {
                    let _ = c.kill();
                }
            }
        });
}
