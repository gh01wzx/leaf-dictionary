// The icons of the programs, drawn from web/favicon.svg by a real browser: icons/leaf.ico (Windows) and icons/leaf.icns (macOS).
// Only needed again when the drawing changes: node scripts/make_icons.mjs
import {readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {ROOT, startBrowser} from '../tests/browser.mjs';

const svg = readFileSync(join(ROOT, 'web', 'favicon.svg'), 'utf8'), browser = await startBrowser(), page = await browser.page('about:blank');
/** A PNG of the drawing. On a Mac an icon keeps a margin of a tenth around it. */
const draw = async (size, share = 1) => Buffer.from(await page.js(`(async () => {
  const image = new Image(); image.src = 'data:image/svg+xml,' + encodeURIComponent(${JSON.stringify(svg.replace('<svg ', '<svg width="1024" height="1024" '))}); await image.decode();
  const canvas = document.createElement('canvas'), side = Math.round(${size} * ${share}), edge = Math.round((${size} - side) / 2); canvas.width = canvas.height = ${size};
  const pen = canvas.getContext('2d'); pen.imageSmoothingQuality = 'high'; pen.drawImage(image, edge, edge, side, side);
  return canvas.toDataURL('image/png').split(',')[1];
})()`), 'base64');

const sizes = [16, 20, 24, 28, 32, 40, 48, 64, 96, 128, 256], pictures = [];      // what Windows asks for from 100 % to 300 %
for (const size of sizes) pictures.push(await draw(size));
const head = Buffer.alloc(6 + 16 * sizes.length); head.writeUInt16LE(1, 2); head.writeUInt16LE(sizes.length, 4);
let offset = head.length;
sizes.forEach((size, i) => {
  const at = 6 + 16 * i; head[at] = head[at + 1] = size % 256; head.writeUInt16LE(1, at + 4); head.writeUInt16LE(32, at + 6);
  head.writeUInt32LE(pictures[i].length, at + 8); head.writeUInt32LE(offset, at + 12); offset += pictures[i].length;
});
writeFileSync(join(ROOT, 'icons', 'leaf.ico'), Buffer.concat([head, ...pictures]));

const parts = [];
for (const [name, size] of [['icp4', 16], ['icp5', 32], ['ic11', 32], ['ic12', 64], ['ic07', 128], ['ic13', 256], ['ic08', 256], ['ic14', 512], ['ic09', 512], ['ic10', 1024]]) {
  const picture = await draw(size, .805), part = Buffer.alloc(8); part.write(name, 'latin1'); part.writeUInt32BE(picture.length + 8, 4); parts.push(part, picture);
}
const whole = Buffer.alloc(8), body = Buffer.concat(parts); whole.write('icns', 'latin1'); whole.writeUInt32BE(body.length + 8, 4);
writeFileSync(join(ROOT, 'icons', 'leaf.icns'), Buffer.concat([whole, body]));
await browser.close();
