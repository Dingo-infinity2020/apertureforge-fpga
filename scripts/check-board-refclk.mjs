// Check CLK0 against the observer's nominal SYS_CLK ratio. No hardware access.
import fs from 'node:fs';

const [file, toleranceArg = '100'] = process.argv.slice(2);
const tolerancePpm = Number(toleranceArg);
if (!file || !Number.isFinite(tolerancePpm) || tolerancePpm <= 0 || tolerancePpm >= 1e6) {
  throw new Error('Usage: node scripts/check-board-refclk.mjs <reference_windows.tsv> [tolerance-ppm]');
}

const [header, ...lines] = fs.readFileSync(file, 'utf8').trim().split(/\r?\n/);
if (header !== 'host_us\twindow_id\tsys_count\tdelta0\tdelta1\tdelta2' || lines.length !== 30) {
  throw new Error('Expected exactly 30 reference windows');
}
const rows = lines.map(line => {
  const fields = line.split('\t');
  const values = fields.map(Number);
  if (fields.length !== 6 || fields.some(field => !/^\d+$/.test(field))
      || values.some(value => !Number.isSafeInteger(value))
      || values.slice(1).some(value => value > 0xffffffff)) {
    throw new Error('Invalid reference window');
  }
  return values;
});
for (let i = 1; i < rows.length; i++) {
  const [time, window, sys] = rows[i];
  const [oldTime, oldWindow, oldSys] = rows[i - 1];
  if (time <= oldTime || window <= oldWindow || sys === oldSys) {
    throw new Error('Observer or capture timestamps did not advance');
  }
}

const targetHz = 161132812.5;
const hzPerCount = 16 * (100e6 / 1e7);
const targetCounts = targetHz / hzPerCount;
const allowedCounts = targetCounts * tolerancePpm / 1e6 + 1; // count quantization
const counts = rows.map(row => row[3]);
const badWindows = counts.filter(count => Math.abs(count - targetCounts) > allowedCounts).length;
console.log(JSON.stringify({
  status: badWindows ? 'CLK0_OUTSIDE_NOMINAL_RATIO' : 'CLK0_NOMINAL_RATIO_PASS',
  targetHz, targetCounts, tolerancePpm, samples: counts.length, badWindows,
  minCounts: Math.min(...counts), maxCounts: Math.max(...counts),
  scope: 'Frequency relative to nominal SYS_CLK; GT lock and jitter not measured',
}, null, 2));
process.exitCode = badWindows ? 1 : 0;
