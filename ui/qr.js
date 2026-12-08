/* 작은 QR 생성기: 바이트 모드, 오류 정정 M. [태블릿으로 열기]가 프로젝트 화면 주소 1줄을 그린다(새 의존성 없이).
   shortcut: 판 1~6(106바이트)까지만 만든다, 주소가 더 길어지면 판 7 이상(판 정보 · 블록 2묶음)을 더한다 */
const QR_M = [null, [16, 10, 1], [28, 16, 1], [44, 26, 1], [32, 18, 2], [43, 24, 2], [27, 16, 4]];  // 판별 [블록당 데이터, 블록당 정정, 블록 수]
const QR_MASKS = [(x, y) => (x + y) % 2, (x, y) => y % 2, (x) => x % 3, (x, y) => (x + y) % 3, (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2,
  (x, y) => x * y % 2 + x * y % 3, (x, y) => (x * y % 2 + x * y % 3) % 2, (x, y) => ((x + y) % 2 + x * y % 3) % 2];  // 0인 칸을 뒤집는다

function qrMul(x, y) {  // GF(256), 다항식 0x11D
  let z = 0;
  for (let i = 7; i >= 0; i--) { z = (z << 1) ^ ((z >>> 7) * 0x11d); z ^= ((y >>> i) & 1) * x; }
  return z;
}
function qrEcc(data, n) {  // 리드-솔로몬 정정 코드 n개
  const div = new Array(n - 1).fill(0).concat(1);
  for (let i = 0, root = 1; i < n; i++, root = qrMul(root, 2)) {
    for (let j = 0; j < n; j++) { div[j] = qrMul(div[j], root); if (j + 1 < n) div[j] ^= div[j + 1]; }
  }
  const rem = new Array(n).fill(0);
  for (const b of data) { const f = b ^ rem.shift(); rem.push(0); div.forEach((c, i) => { rem[i] ^= qrMul(c, f); }); }
  return rem;
}
function qrFormat(mask) {  // 형식 정보 15비트(정정 M = 00)
  let r = mask;
  for (let i = 0; i < 10; i++) r = (r << 1) ^ ((r >>> 9) * 0x537);
  return ((mask << 10) | r) ^ 0x5412;
}
function qrPenalty(m) {
  const n = m.length, lines = [];
  let p = 0, dark = 0;
  for (let i = 0; i < n; i++) lines.push(m[i], m.map((r) => r[i]));
  for (const l of lines) {
    for (let i = 1, run = 1; i <= n; i++) {
      if (i < n && l[i] === l[i - 1]) run++;
      else { if (run >= 5) p += run - 2; run = 1; }
    }
    const s = "0000" + l.map((b) => (b ? 1 : 0)).join("") + "0000";
    for (const pat of ["00001011101", "10111010000"]) for (let k = s.indexOf(pat); k >= 0; k = s.indexOf(pat, k + 1)) p += 40;
  }
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    if (m[y][x]) dark++;
    if (x < n - 1 && y < n - 1 && m[y][x] === m[y][x + 1] && m[y][x] === m[y + 1][x] && m[y][x] === m[y + 1][x + 1]) p += 3;
  }
  return p + (Math.ceil(Math.abs(dark * 20 - n * n * 10) / (n * n)) - 1) * 10;
}
function qrMatrix(text) {  // 칸[y][x] (true = 검정). 너무 길면 null
  const bytes = [...new TextEncoder().encode(text)];
  let ver = 1;
  while (ver < QR_M.length && QR_M[ver][0] * QR_M[ver][2] < bytes.length + 2) ver++;
  if (ver >= QR_M.length) return null;
  const [dn, en, bn] = QR_M[ver], total = dn * bn, size = ver * 4 + 17, bits = [];
  const put = (v, n) => { for (let i = n - 1; i >= 0; i--) bits.push((v >>> i) & 1); };
  put(4, 4); put(bytes.length, 8); bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, total * 8 - bits.length)); put(0, (8 - bits.length % 8) % 8);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let pad = 0xec; data.length < total; pad ^= 0xec ^ 0x11) data.push(pad);
  const blocks = [...Array(bn)].map((_, b) => data.slice(b * dn, (b + 1) * dn)), eccs = blocks.map((b) => qrEcc(b, en)), cw = [];
  for (let i = 0; i < dn; i++) blocks.forEach((b) => cw.push(b[i]));
  for (let i = 0; i < en; i++) eccs.forEach((e) => cw.push(e[i]));

  const m = [...Array(size)].map(() => Array(size).fill(false)), fn = m.map((r) => r.map(() => false));
  const set = (x, y, d) => { m[y][x] = d; fn[y][x] = true; };
  for (let i = 0; i < size; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  for (const [cx, cy] of [[3, 3], [size - 4, 3], [3, size - 4]]) {
    for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
      const d = Math.max(Math.abs(dx), Math.abs(dy)), x = cx + dx, y = cy + dy;
      if (x >= 0 && x < size && y >= 0 && y < size) set(x, y, d !== 2 && d !== 4);
    }
  }
  if (ver > 1) {  // 판 2~6은 정렬 무늬가 오른쪽 아래 1개
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(size - 7 + dx, size - 7 + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
  }
  const format = (mask) => {
    const b = qrFormat(mask), bit = (i) => ((b >>> i) & 1) === 1;
    for (let i = 0; i <= 5; i++) set(8, i, bit(i));
    set(8, 7, bit(6)); set(8, 8, bit(7)); set(7, 8, bit(8));
    for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(i));
    set(8, size - 8, true);
  };
  format(0);  // 자리를 먼저 잡는다
  for (let right = size - 1, i = 0; right >= 1; right -= 2) {
    if (right === 6) right = 5;  // 세로 타이밍 줄은 건너뛴다
    for (let v = 0; v < size; v++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = ((right + 1) & 2) === 0 ? size - 1 - v : v;
      if (!fn[y][x] && i < cw.length * 8) { m[y][x] = ((cw[i >>> 3] >>> (7 - (i & 7))) & 1) === 1; i++; }
    }
  }
  const flip = (k) => { for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fn[y][x] && QR_MASKS[k](x, y) === 0) m[y][x] = !m[y][x]; };
  let best = 0, low = Infinity;
  for (let k = 0; k < 8; k++) {
    flip(k); format(k);
    const p = qrPenalty(m);
    if (p < low) { low = p; best = k; }
    flip(k);  // 같은 마스크를 한 번 더 뒤집으면 원래대로
  }
  flip(best); format(best);
  return m;
}
