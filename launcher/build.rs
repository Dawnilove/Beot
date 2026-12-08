// exe 파일 자체의 아이콘(탐색기·바로가기·작업 표시줄). 창 아이콘은 main.rs의 with_icon이 맡는다
fn main() {
    println!("cargo:rerun-if-changed=../ui/logo/beot.ico");
    winres::WindowsResource::new().set_icon("../ui/logo/beot.ico").compile().expect("아이콘을 exe에 넣지 못했다(Windows SDK rc.exe 필요)");
}
