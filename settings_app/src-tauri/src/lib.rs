use std::fs;
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

static SERVER_CHILD: Mutex<Option<Child>> = Mutex::new(None);

/// 定位 wb_settings_server.py：以编译期清单目录推导项目根，兜底当前目录。
fn server_script() -> PathBuf {
    let manifest = PathBuf::from(env!("CARGO_MANIFEST_DIR")); // .../settings_app/src-tauri
    let root = manifest.join("../..").canonicalize().unwrap_or(manifest.join("../.."));
    let candidate = root.join("scripts").join("wb_settings_server.py");
    if candidate.exists() {
        return candidate;
    }
    // 兜底：相对当前工作目录
    std::env::current_dir()
        .unwrap_or_default()
        .join("scripts")
        .join("wb_settings_server.py")
}

fn find_python() -> &'static str {
    for cand in ["python", "py", "python3"] {
        if Command::new(cand)
            .arg("--version")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(0x08000000) // CREATE_NO_WINDOW：GUI 子系统下防弹黑框
            .status()
            .is_ok()
        {
            return cand;
        }
    }
    "python"
}

/// 启动本地 Python 数据服务，等待其写端口文件后返回端口。
fn start_server() -> Result<u16, String> {
    let script = server_script();
    if !script.exists() {
        return Err(format!("找不到数据服务脚本: {}", script.display()));
    }
    let base = script.parent().unwrap().to_path_buf();
    let port_file = base.join("_settings_server_port.txt");
    let _ = fs::remove_file(&port_file);

    let py = find_python();
    let parent_pid = std::process::id();
    let child = Command::new(py)
        .arg(&script)
        .arg("--port")
        .arg("0")
        .arg("--parent-pid")
        .arg(parent_pid.to_string())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .creation_flags(0x08000000) // CREATE_NO_WINDOW：数据服务不带黑框
        .current_dir(&base)
        .spawn()
        .map_err(|e| format!("启动数据服务失败: {}", e))?;

    *SERVER_CHILD.lock().unwrap() = Some(child);

    // 轮询端口文件（python 先绑定再写文件，无竞态）
    for _ in 0..150 {
        if let Ok(txt) = fs::read_to_string(&port_file) {
            if let Ok(port) = txt.trim().parse::<u16>() {
                if port > 0 {
                    return Ok(port);
                }
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    Err("数据服务启动超时（未写端口文件）".into())
}

fn kill_server() {
    if let Ok(mut guard) = SERVER_CHILD.lock() {
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // 先起数据服务；失败则以错误页提示
    let (url, err) = match start_server() {
        Ok(port) => (format!("http://127.0.0.1:{}/", port), None),
        Err(e) => ("about:blank".to_string(), Some(e)),
    };

    tauri::Builder::default()
        .setup(move |app| {
            use tauri::WebviewUrl;
            let web_url: WebviewUrl = match url.parse() {
                Ok(u) => WebviewUrl::External(u),
                Err(_) => WebviewUrl::App("index.html".into()),
            };
            let mut builder = tauri::WebviewWindowBuilder::new(app, "main", web_url)
                .title("设置 · 微信/QQ 自动客服")
                .inner_size(1180.0, 780.0)
                .min_inner_size(900.0, 600.0)
                // 设置面板为静态表单：禁用 GPU 合成，强制软件光栅。
                // 既消除 WebView2 合成撕裂/行重影，又省内存省资源（符合小巧低占用要求）。
                .additional_browser_args("--disable-gpu --disable-gpu-compositing --disable-accelerated-2d-canvas")
                .center();
            if let Some(e) = err.clone() {
                // 附加一句说明（about:blank 无法注入，这里仅占位）
                let _ = e;
            }
            builder = builder.visible(true);
            builder.build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|_handle, event| {
            if let tauri::RunEvent::Exit = event {
                kill_server();
            }
        });
}
