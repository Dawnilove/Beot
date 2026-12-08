// 첫 그림 전에 테마를 붙인다(<head>의 동기 <script src>로 부른다). CSP가 인라인 스크립트를 막아서 파일로 둔다.
// 순서: 저장값(beot-theme-v5)이 4테마 중 하나면 그것 → 아니면 OS가 어두우면 벼루, 그 밖은 먹. OS 값은 저장하지 않는다(고를 때만 저장).
// 옛 시안 저장값(beot-theme-v4)은 읽지 않는다. 저장소 · matchMedia가 없거나 예외를 던지면 먹이다.
(function () {
  var theme = "mun-meok";
  try {
    var saved = localStorage.getItem("beot-theme-v5");
    if (/^mun-(meok|hanji|but|byeoru)$/.test(saved)) theme = saved;
    else if (matchMedia("(prefers-color-scheme: dark)").matches) theme = "mun-byeoru";
  } catch (_) { /* 저장소나 matchMedia를 못 쓰면 먹 */ }
  document.documentElement.dataset.theme = theme;
})();
