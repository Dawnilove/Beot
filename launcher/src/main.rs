// beot.exe 하나로 쓴다. 설계: ROADMAP 3-3(통합 앱)
//  - `--webview-window <주소>`(앱 서버가 부른다): WebView2 창 하나로 그 주소를 보인다. 창 프로세스만 따로 끝나고 앱 서버·트레이는 남는다
//  - 인자 없이 열면(더블클릭) 앱 화면: app/beot-cli.exe app 을 창 없이 띄우고 바로 끝난다(화면은 app 쪽이 연다. 이미 떠 있으면 그 화면만 다시 연다)
//  - 인자가 있으면(PowerShell) 명령줄 도구: app/beot-cli.exe에 그대로 넘기고 출력·종료 코드를 돌려준다
// 콘솔 프로그램으로 만든다(PowerShell이 끝나기를 기다리고 출력이 이어지게). 창 모드에서는 콘솔을 곧바로 뗀다.
// 토큰은 읽지 않는다.

use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};

const NO_WINDOW: u32 = 0x0800_0000; // CREATE_NO_WINDOW

fn beot_exe() -> PathBuf {
    if let Some(p) = std::env::var_os("BEOT_EXE") {
        return PathBuf::from(p);
    }
    std::env::current_exe().ok().and_then(|p| p.parent().map(|d| d.join("app").join("beot-cli.exe"))).unwrap_or_else(|| PathBuf::from("beot-cli.exe"))
}

/// 포터블이면 beot.exe 옆 data 폴더(beot.exe 옆에 표시 파일 portable). paths.portable_root와 같은 규칙이다
fn portable_root() -> Option<PathBuf> {
    let dir = std::env::current_exe().ok()?.parent()?.to_path_buf();
    dir.join("portable").is_file().then(|| dir.join("data"))
}

/// %LOCALAPPDATA%\Beot (포터블은 data\Local). paths.local_home과 같다
fn local_dir() -> Option<PathBuf> {
    portable_root().map(|d| d.join("Local")).or_else(|| std::env::var_os("LOCALAPPDATA").map(|p| PathBuf::from(p).join("Beot")))
}

/// 오류를 %LOCALAPPDATA%\Beot\launcher.log 에 덧붙인다. 콘솔이 없는 프로그램이라 이것이 유일한 단서다.
fn log_line(msg: &str) {
    let Some(dir) = local_dir() else { return };
    let _ = std::fs::create_dir_all(&dir);
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(dir.join("launcher.log")) {
        use std::io::Write;
        let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "[{secs}] {msg}");
    }
}

#[link(name = "kernel32")]
extern "system" {
    fn FreeConsole() -> i32;
}
#[link(name = "user32")]
extern "system" {
    fn MessageBoxW(hwnd: isize, text: *const u16, caption: *const u16, kind: u32) -> i32;
}

/// 창도 콘솔도 없어서 실패를 알릴 곳이 이것뿐이다.
fn alert(msg: &str) {
    unsafe {
        MessageBoxW(0, wide(msg).as_ptr(), wide("벗").as_ptr(), 0x10); // MB_ICONERROR
    }
}

/// 인자가 있으면 명령줄 도구로 쓴다: app/beot-cli.exe에 그대로 넘기고(콘솔·입출력을 물려준다) 종료 코드를 돌려준다.
fn run_cli(args: Vec<std::ffi::OsString>) -> ! {
    let cli = beot_exe();
    match Command::new(&cli).args(&args).status() {
        Ok(st) => std::process::exit(st.code().unwrap_or(1)),
        Err(e) => {
            eprintln!("명령줄 도구를 실행하지 못했다: {e}\n찾은 위치: {}\n압축을 폴더째 풀었는지 확인한다(app 폴더가 beot.exe 옆에 있어야 한다).", cli.display());
            std::process::exit(1);
        }
    }
}

// 창 제목. 이미 열린 창을 찾는 열쇠도 이것이다(창 프로세스는 하나만 둔다)
const TITLE: &str = "벗";
const WIDTH: f64 = 1180.0; // paths.APP_WINDOW_SIZE와 같게 맞춘다
const HEIGHT: f64 = 780.0;

#[link(name = "user32")]
extern "system" {
    fn FindWindowW(class: *const u16, title: *const u16) -> isize;
    fn ShowWindow(hwnd: isize, cmd: i32) -> i32;
    fn SetForegroundWindow(hwnd: isize) -> i32;
    fn IsIconic(hwnd: isize) -> i32;
    fn GetSystemMetrics(index: i32) -> i32;
}
#[link(name = "shell32")]
extern "system" {
    fn ShellExecuteW(hwnd: isize, op: *const u16, file: *const u16, params: *const u16, dir: *const u16, show: i32) -> isize;
}

/// 창 제목 = 페이지 제목. 포터블은 뒤에 표시를 붙인다: 같은 PC의 설치판 창과 구별하고, raise_existing이 남의 창을 집지 않게 한다
fn window_title(page: &str) -> String {
    if portable_root().is_some() { format!("{page} · 포터블") } else { page.to_string() }
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}

/// 외부 주소는 기본 브라우저로 보낸다. http(s)만 허용한다(file:·실행 파일 경로 등은 막는다).
fn open_external(url: &str) {
    if url.starts_with("http://") || url.starts_with("https://") {
        unsafe {
            ShellExecuteW(0, wide("open").as_ptr(), wide(url).as_ptr(), std::ptr::null(), std::ptr::null(), 1);
        }
    }
}

/// 창 제목이 "벗" 또는 새 결정 수를 붙인 "(3) 벗"·"(9+) 벗"인가. 페이지 제목이 이 꼴일 때만 창 제목에 옮긴다(프로젝트 화면으로 가도 제목이 같다).
fn is_app_title(t: &str) -> bool {
    t == TITLE || t.strip_suffix(" 벗").and_then(|n| n.strip_prefix('(')).and_then(|n| n.strip_suffix(')')).map_or(false, |n| {
        let d = n.strip_suffix('+').unwrap_or(n);
        !d.is_empty() && d.len() <= 2 && d.bytes().all(|c| c.is_ascii_digit())
    })
}

/// 같은 창에서 이동을 허용하는 프로젝트 주소: 입구가 만든 프로젝트 주소(https://r-<소문자 16진 10자>.<도메인>/…)와 이 PC의 프로젝트 서버(포트 8780).
/// 그 밖의 외부 주소는 기본 브라우저로 보낸다.
fn is_room_url(u: &str) -> bool {
    if u.starts_with("http://127.0.0.1:8780/") {
        return true;
    }
    let Some(rest) = u.strip_prefix("https://r-") else { return false };
    let Some((id, tail)) = rest.split_at_checked(10) else { return false };
    if !id.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)) {
        return false;
    }
    let Some(host_rest) = tail.strip_prefix('.') else { return false };
    let host = host_rest.split(['/', '#', '?']).next().unwrap_or("");
    host.contains('.') && !host.starts_with('.') && host.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'.' || c == b'-')
}

/// 이미 열린 벗 창이 있으면 앞으로 가져오고 true.
fn raise_existing() -> bool {
    unsafe {
        // 클래스까지 맞춘다: 제목이 같은 Edge 앱 창(옛 방식)을 잘못 집지 않게(tao 기본 클래스 이름). 제목은 "벗" 또는 "(n) 벗"
        let titles = std::iter::once(TITLE.to_string()).chain((1..=9).map(|n| format!("({n}) {TITLE}"))).chain(std::iter::once(format!("(9+) {TITLE}")));
        let h = titles.map(|t| FindWindowW(wide("Window Class").as_ptr(), wide(&window_title(&t)).as_ptr())).find(|&h| h != 0).unwrap_or(0);
        if h == 0 {
            return false;
        }
        if IsIconic(h) != 0 {
            ShowWindow(h, 9); // SW_RESTORE
        }
        SetForegroundWindow(h);
        true
    }
}

/// WebView2 대신 쓰는 폴백: paths.open_url과 같은 순서(Edge·Chrome 앱 창 → 기본 브라우저). 주소는 로컬 앱 서버 것이라 토큰이 없다.
fn open_fallback(url: &str) {
    for (var, rel) in [("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"), ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
                       ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"), ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe")] {
        let Some(base) = std::env::var_os(var) else { continue };
        let exe = PathBuf::from(base).join(rel);
        if exe.is_file() && Command::new(&exe).arg(format!("--app={url}")).arg(format!("--window-size={},{}", WIDTH as u32, HEIGHT as u32)).creation_flags(0x0000_0208).spawn().is_ok() {
            log_line(&format!("폴백: 앱 창으로 열었다({})", exe.display()));
            return;
        }
    }
    log_line("폴백: 기본 브라우저로 열었다");
    open_external(url);
}

/// ~/Beot/app/launcher.json 의 {"software_render": true|false}. 없거나 읽지 못하면 None(기본값을 쓴다). 작은 파일이라 JSON 라이브러리 없이 글자로 찾는다
fn software_render_setting() -> Option<bool> {
    let home = match portable_root() { Some(d) => d.join("Beot"), None => PathBuf::from(std::env::var_os("USERPROFILE")?).join("Beot") };
    let p = home.join("app").join("launcher.json");
    parse_software_render(&std::fs::read_to_string(p).ok()?)
}

fn parse_software_render(json: &str) -> Option<bool> {
    let s: String = json.chars().filter(|c| !c.is_whitespace()).collect();
    let rest = &s[s.find("\"software_render\":")? + 18..];
    if rest.starts_with("true") { Some(true) } else if rest.starts_with("false") { Some(false) } else { None }
}

/// GPU 가속을 끌지(WebView2 --disable-gpu). 설정 파일이 먼저, 없으면 원격 데스크톱(RDP) 세션일 때 켠다.
/// 한계: AnyDesk 같은 화면 공유는 콘솔 세션 그대로라 감지할 수 없다 → 그때는 launcher.json 으로 켠다
fn use_software_render() -> bool {
    let remote = unsafe { GetSystemMetrics(0x1000) != 0 }; // SM_REMOTESESSION
    let on = software_render_setting().unwrap_or(remote);
    log_line(&format!("소프트웨어 렌더링 {} (원격 세션: {remote})", if on { "켬" } else { "끔" }));
    on
}

/// WebView2 창 하나. 창 X는 이 프로세스만 끝낸다. 런타임이 없거나 창을 못 만들면 open_fallback 으로 연다(앱 서버가 런타임을 먼저 점검하지만 한 번 더 막는다).
fn run_window(url: String) {
    use tao::{
        dpi::LogicalSize,
        event::{Event, WindowEvent},
        event_loop::{ControlFlow, EventLoop},
        platform::windows::IconExtWindows,
        window::{Icon, WindowBuilder},
    };
    use wry::{NewWindowResponse, WebContext, WebViewBuilder, WebViewBuilderExtWindows};
    // 창은 로컬 앱 서버 주소만 연다
    if !url.starts_with("http://127.0.0.1:") {
        log_line(&format!("허용하지 않는 주소: {url}"));
        return;
    }
    // 런타임이 없으면 빈 창을 띄우지 않고 창을 만들기 전에 폴백한다. BEOT_FORCE_NO_WEBVIEW2=1 은 런타임이 있는 PC에서 폴백을 시험하는 용도(릴리스 동작 무관)
    if std::env::var_os("BEOT_FORCE_NO_WEBVIEW2").is_some_and(|v| v == "1") || wry::webview_version().is_err() {
        log_line("WebView2 런타임이 없다");
        return open_fallback(&url);
    }
    if raise_existing() {
        return;
    }
    let origin = url.split('/').take(3).collect::<Vec<_>>().join("/") + "/";
    let event_loop = EventLoop::new();
    // 아이콘은 exe 자원(build.rs가 넣은 beot.ico, 번호 1)에서 읽는다
    let icon = Icon::from_resource(1, None).ok();
    let window = match WindowBuilder::new().with_title(window_title(TITLE)).with_window_icon(icon).with_inner_size(LogicalSize::new(WIDTH, HEIGHT)).build(&event_loop) {
        Ok(w) => std::rc::Rc::new(w),
        Err(e) => {
            log_line(&format!("창을 만들지 못했다: {e}"));
            return open_fallback(&url);
        }
    };
    let w2 = window.clone();
    // 쿠키·캐시는 설치 폴더가 아니라 사용자 폴더에 둔다
    let data_dir = local_dir().map(|d| d.join("webview")); // 포터블은 따로: 한 폴더를 두 브라우저 프로세스가 같이 쓰지 못한다
    let mut ctx = WebContext::new(data_dir);
    let o1 = origin.clone();
    let mut builder = WebViewBuilder::new_with_web_context(&mut ctx);
    if use_software_render() {
        // 인자를 주면 wry 기본 인자가 대체되므로 기본값을 함께 적는다
        builder = builder.with_additional_browser_args("--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection --disable-gpu");
    }
    let built = builder
        .with_url(&url)
        .with_devtools(false)
        // 우클릭 메뉴를 끈다(입력칸의 복사·붙여넣기 단축키는 그대로 된다)
        // __BEOT_WEBVIEW: 앱 화면이 "같은 창에서 프로젝트 화면으로 이동"해도 되는지 아는 표지(Edge 앱 창 폴백에는 없다)
        .with_initialization_script("window.__BEOT_WEBVIEW=1;document.addEventListener('contextmenu', e => e.preventDefault());")
        // 앱 화면이 새 결정 수를 "(2) 벗"으로 알리면 창 제목에 옮긴다
        .with_document_title_changed_handler(move |t| {
            if is_app_title(&t) {
                w2.set_title(&window_title(&t));
            }
        })
        .with_navigation_handler(move |u| {
            if u.starts_with(&o1) || is_room_url(&u) {
                return true;
            }
            open_external(&u);
            false
        })
        .with_new_window_req_handler(|u, _| {
            open_external(&u);
            NewWindowResponse::Deny
        })
        .build(&*window);
    let _webview = match built {
        Ok(v) => v,
        Err(e) => {
            log_line(&format!("WebView2를 만들지 못했다: {e}"));
            return open_fallback(&url);
        }
    };
    // 앱 서버(트레이 [종료])가 끝나면 이 창도 닫는다: 3번 연달아 접속이 안 되면 끝낸다. 프로젝트 화면으로 이동해 있어도 앱 서버는 살아 있어야 한다
    if let Some(addr) = origin.strip_prefix("http://").map(|h| h.trim_end_matches('/').to_string()).and_then(|h| h.parse::<std::net::SocketAddr>().ok()) {
        std::thread::spawn(move || {
            let mut fails = 0;
            loop {
                std::thread::sleep(std::time::Duration::from_secs(5));
                fails = if std::net::TcpStream::connect_timeout(&addr, std::time::Duration::from_secs(2)).is_ok() { 0 } else { fails + 1 };
                if fails >= 3 {
                    log_line("앱 서버가 끝나 창을 닫는다");
                    std::process::exit(0);
                }
            }
        });
    }
    event_loop.run(move |event, _, flow| {
        *flow = ControlFlow::Wait;
        let _ = (&_webview, &window); // 창이 살아 있는 동안 웹뷰와 창을 붙들어 둔다
        if let Event::WindowEvent { event: WindowEvent::CloseRequested, .. } = event {
            // 이벤트 루프를 정상 종료하면 웹뷰를 정리하다 멈추는 일이 있어(확인함) 바로 프로세스를 끝낸다
            std::process::exit(0);
        }
    });
}

fn main() {
    let args: Vec<std::ffi::OsString> = std::env::args_os().skip(1).collect();
    if args.len() == 2 && args[0] == "--webview-window" {
        unsafe {
            FreeConsole();
        }
        return run_window(args[1].to_string_lossy().into_owned());
    }
    if !args.is_empty() {
        run_cli(args);
    }
    unsafe {
        FreeConsole();
    }
    log_line("시작");
    let cli = beot_exe();
    // 입출력을 null로 막는다: 콘솔을 뗀 뒤라 자식에게 물려줄 핸들이 없다(안 막으면 os error 6)
    match Command::new(&cli).arg("app").creation_flags(NO_WINDOW).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn() {
        Ok(_) => log_line("앱 화면을 열었다"),
        Err(e) => {
            log_line(&format!("앱 화면을 열지 못했다: {e}"));
            alert(&format!("앱 화면을 열지 못했다: {e}\n찾은 위치: {}\n압축을 폴더째 풀었는지 확인한다(app 폴더가 beot.exe 옆에 있어야 한다).", cli.display()));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn room_url_rules() {
        assert!(is_room_url("https://r-0123456789.example.com/ui#k=tk_x"));
        assert!(is_room_url("https://r-abcdef0123.a.b.example.co.kr/ui"));
        assert!(is_room_url("http://127.0.0.1:8780/ui#k=tk_x"));
        for bad in ["https://evil.com/", "https://r-0123456789/", "https://r-01234567.example.com/", "https://r-0123456789.example.com@evil.com/",
                    "https://r-ABCDEF0123.example.com/", "http://r-0123456789.example.com/", "http://127.0.0.1:8781/", "http://127.0.0.1:8780.evil.com/", "https://r-0123456789..com/"] {
            assert!(!is_room_url(bad), "{bad}");
        }
    }

    #[test]
    fn software_render_rules() {
        assert_eq!(parse_software_render("{\"software_render\": true}"), Some(true));
        assert_eq!(parse_software_render("{ \"a\":1,\n \"software_render\" : false }"), Some(false));
        for bad in ["", "{}", "{\"software_render\": 1}", "{\"software_render\": \"true\"}", "not json"] {
            assert_eq!(parse_software_render(bad), None, "{bad}");
        }
    }

    #[test]
    fn app_title_rules() {
        for ok in ["벗", "(1) 벗", "(12) 벗", "(9+) 벗"] {
            assert!(is_app_title(ok), "{ok}");
        }
        for bad in ["", "벗 프로젝트", "() 벗", "(123) 벗", "(a) 벗", "( 1) 벗"] {
            assert!(!is_app_title(bad), "{bad}");
        }
    }
}
