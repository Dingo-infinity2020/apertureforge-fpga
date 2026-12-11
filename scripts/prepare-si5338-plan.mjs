// Convert the audited local vendor export to a build-local, inert table.
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const [header, output] = process.argv.slice(2);
if (!header || !output) throw Error('Usage: prepare-si5338-plan.mjs <vendor-header> <new-plan.tsv>');
const bytes = fs.readFileSync(header);
const hash = createHash('sha256').update(bytes).digest('hex');
if (hash !== '68f455355edfd0b6e08b8f3058397922eba4026c397211a200298b7532d4c5b8') {
  throw Error('Expected the audited Chapter 4 export');
}
let page = 0;
const pages = [];
const rows = [];
for (const match of bytes.toString().matchAll(/\{\s*(\d+)\s*,\s*(0x[\da-f]+|\d+)\s*,\s*(0x[\da-f]+|\d+)\s*\}/gi)) {
  const [address, value, mask] = match.slice(1).map(Number);
  if (address === 255) {
    page = value;
    pages.push(page);
  } else if (mask) {
    if (page === 0 && address >= 218 && !(address === 242 && mask === 2)) throw Error('Unexpected control write');
    if (page === 1 && address > 91) throw Error('Unexpected page-one address');
    if (page === 0 && address === 27 && (mask & 127)) throw Error('Cannot change I2C address');
    rows.push([page, address, value, mask]);
  }
}
if (pages.join() !== '1,0' || rows.length !== 235 || new Set(rows.map(r => r.slice(0, 2).join())).size !== rows.length) {
  throw Error('Unexpected vendor table structure');
}
fs.writeFileSync(path.resolve(output), rows.map(row => row.join('\t')).join('\n') + '\n', { flag: 'wx' });
console.log(`Prepared ${rows.length} masked RAM entries, vendor SHA-256 ${hash}`);
