import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const [kind, target] = process.argv.slice(2);
const build = path.resolve(target ?? '');
const allowed = path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform === 'win32'
  ? 'D:/work/build/apertureforge-fpga'
  : path.join(process.env.HOME, 'apertureforge/build')));
if (!['sim', 'build'].includes(kind) || !target || path.dirname(build) !== allowed
    || !path.basename(build).startsWith('cx-') || fs.existsSync(build)) {
  throw new Error('Specify sim|build and a fresh external cx- directory');
}
const files = [
  'rtl/i2c_register_readonly.sv', 'sim/tb_i2c_register_readonly.sv',
  'rtl/af_board_clock_diagnostic.sv', 'rtl/af_refclk_observer.sv', 'rtl/af_refclk_meter.sv',
  'constraints/af_board_clock_diagnostic.xdc', 'constraints/af_board_refclks.xdc',
  'tcl/board_clock_diagnostic.tcl', 'scripts/prepare-board-clock-diagnostic.mjs',
];
fs.mkdirSync(build);
for (const file of files) {
  const frozen = path.join(build, 'source', file);
  fs.mkdirSync(path.dirname(frozen), { recursive: true });
  fs.copyFileSync(path.join(root, file), frozen);
}
execFileSync(process.execPath, [path.join(root, 'scripts/phase2-snapshot.mjs'), build, ...files], {
  cwd: root, stdio: 'inherit',
});
