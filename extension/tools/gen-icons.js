// 生成商擎 AI 扩展图标（纯 Node，无第三方依赖）
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(data.length, 0);
  const typeBuf = Buffer.from(type, 'ascii');
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
  return Buffer.concat([len, typeBuf, data, crcBuf]);
}

function encodePNG(w, h, rgba) {
  const sig = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr[8] = 8;       // bit depth
  ihdr[9] = 6;       // color type RGBA
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) {
    raw[y * (w * 4 + 1)] = 0; // filter none
    rgba.copy(raw, y * (w * 4 + 1) + 1, y * w * 4, (y + 1) * w * 4);
  }
  const idat = zlib.deflateSync(raw, { level: 9 });
  return Buffer.concat([
    sig,
    chunk('IHDR', ihdr),
    chunk('IDAT', idat),
    chunk('IEND', Buffer.alloc(0))
  ]);
}

const NAVY = [10, 14, 39];
const NEON = [204, 255, 0];
const GREEN = [123, 255, 0];

function lerp(a, b, t) {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
}

function render(size) {
  const rgba = Buffer.alloc(size * size * 4);
  const c = size / 2;
  const radius = Math.max(2, size * 0.18);

  const inRounded = (x, y) => {
    const dx = Math.min(Math.max(x, radius), size - radius);
    const dy = Math.min(Math.max(y, radius), size - radius);
    const dist = Math.hypot(x - dx, y - dy);
    return dist <= radius;
  };

  const ringR1 = size * 0.21;
  const ringR2 = size * 0.40;
  const dotR = size * 0.115;
  const tickHalf = size * 0.34;
  const tickW = Math.max(1.5, size * 0.085);
  const tickLen = size * 0.26;

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = (y * size + x) * 4;
      let col = NAVY;
      let a = 255;

      if (!inRounded(x, y)) {
        a = 0;
      } else {
        const t = (x + y) / (2 * (size - 1));
        col = lerp(NEON, GREEN, t);
        const d = Math.hypot(x - c, y - c);

        // 雷达外环
        if (d >= ringR1 && d <= ringR2) col = NAVY;
        // 中心点
        if (d <= dotR) col = NAVY;

        // 十字刻度
        const onTick =
          (Math.abs(x - c) <= tickW && Math.abs(y - c) >= tickHalf - tickW && Math.abs(y - c) <= tickHalf + tickLen) ||
          (Math.abs(y - c) <= tickW && Math.abs(x - c) >= tickHalf - tickW && Math.abs(x - c) <= tickHalf + tickLen);
        if (onTick) col = NAVY;
      }

      rgba[idx] = col[0];
      rgba[idx + 1] = col[1];
      rgba[idx + 2] = col[2];
      rgba[idx + 3] = a;
    }
  }
  return encodePNG(size, size, rgba);
}

const dir = path.join(__dirname, '..', 'icons');
if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });

[16, 32, 48, 128].forEach(s => {
  const file = path.join(dir, `icon${s}.png`);
  fs.writeFileSync(file, render(s));
  console.log('written', file, fs.statSync(file).size, 'bytes');
});