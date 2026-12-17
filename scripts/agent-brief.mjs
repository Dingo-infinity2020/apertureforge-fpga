// Read-only Gemini/Codex briefing. No fetch, index refresh, hardware access or writes.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, realpathSync, statSync } from 'node:fs';
import { hostname } from 'node:os';
import { join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const route = 'docs/kids-continuous-milestones.zh-CN.md';
const handoff = 'HANDOFF.zh-CN.md';

function read(name) {
  const text = readFileSync(join(root, name), 'utf8').replaceAll('\r\n', '\n');
  if (!text.trim()) throw new Error('空文件 ' + name);
  return text;
}

function git(args, timeout = 10000) {
  return execFileSync('git', ['--no-optional-locks', ...args], {
    cwd: root, encoding: 'utf8', timeout, stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'Never' }
  }).trimEnd();
}

// A missing current section must never select a similarly named historical entry.
export function currentHandoff(text) {
  const headings = [...text.matchAll(/^## +[^\n]+/gm)];
  const matches = headings.filter(h => /^## +(?:零、)?最新交接(?:[ （(]|$)/.test(h[0]));
  if (matches.length !== 1 || matches[0] !== headings[0])
    throw new Error('需要唯一且位于首个二级标题的“最新交接”。核对是否为旧检出或错误挂载。');
  const body = text.slice(headings[0].index, headings[1]?.index).trim();
  if (!body.split('\n').slice(1).join('').trim()) throw new Error('最新交接缺少正文');
  return body;
}

export function stageText(text, stage) {
  const headings = [...text.matchAll(/^#{2,3} +[^\n]+/gm)];
  const idx = headings.findIndex(h => h[0].split(/\s+/)[1] === stage);
  if (idx < 0) throw new Error('未找到任务书章节 ' + stage);
  return text.slice(headings[idx].index, headings[idx + 1]?.index).trim();
}

export function remoteStatus(head, branch, result) {
  const target = 'refs/heads/' + branch;
  const fields = result.trim().split(/\s+/);
  if (!branch || fields.length !== 2 || fields[1] !== target || !/^(?:[\da-f]{40}|[\da-f]{64})$/.test(fields[0]))
    throw new Error('未找到目标远端分支的唯一 SHA');
  return { sha: fields[0], matches: head === fields[0] };
}

const recovery = 'docs/a-recovery.zh-CN.md';
const offline = ['BUILD', 'DATA', 'START', 'STOP', 'POWER'];
const live = ['LINK', ...Array.from({ length: 8 }, (_, i) => 'CH' + (i + 1))];

function reportExists(name) {
  try {
    const path = realpathSync(resolve(root, name));
    const allowed = [join(root, 'reports'), resolve(root, '../../build')];
    if (!allowed.some(dir => path.startsWith(dir + sep))) return false;
    const stat = statSync(path);
    return stat.isFile() && stat.size > 0;
  } catch {
    return false;
  }
}

// Only checks recorded prerequisites. No hardware access, no approval of report content.
export function recoveryStatus(text, before, exists = reportExists) {
  const ids = [...offline, ...live];
  if (before !== undefined && !live.includes(before)) throw new Error('目标须为 LINK 或 CH1–CH8');
  const rows = [...text.matchAll(/^- \[([ x])\] (\w+) ([^|\n]+)\|[ \t]*(.*)$/gm)];
  if (rows.map(row => row[2]).join(',') !== ids.join(','))
    throw new Error('恢复清单缺项、重复或顺序错误，检查 ' + recovery);
  const pending = [];
  for (const [line, mark, id, , note] of rows) {
    if (mark === ' ') {
      pending.push(id);
      continue;
    }
    const file = /^证据=(.+)$/.exec(note.trim())?.[1].trim();
    if (!file || !exists(file)) throw new Error('缺少非空证据报告 ' + line);
    if (live.includes(id) && pending.length)
      throw new Error(id + ' 越级勾选，前置缺项 ' + pending.join(' '));
  }
  const blocked = before ? pending.filter(id => ids.indexOf(id) < ids.indexOf(before)) : [];
  return { pending, blocked, lines: rows.map(row => row[0]) };
}

export function d0Gate(report) {
  if (report?.scope !== 'D0_HOST_AND_A0' || !Array.isArray(report.blockers))
    throw new Error('D0 报告格式错误');
  if (report.status === 'PREFLIGHT_ONLY' && report.blockers.length === 0 &&
      report.host?.status === 'HOST_IDLE' && report.replay?.observed === 'OFFLINE_PASS' &&
      report.replay?.run && report.matrix?.observed === 'OFFLINE_PASS' && report.matrix?.run &&
      report.replay8?.observed === 'OFFLINE_PASS' && report.replay8?.run &&
      report.stop?.observed === 'OFFLINE_PASS' && report.stop?.run &&
      report.guard?.observed === 'OFFLINE_PASS' && report.guard?.run &&
      report.guard?.passed === report.guard?.required && Number.isInteger(report.guard?.required) &&
      report.guard.required === 19 && Array.isArray(report.guard.blockers) && report.guard.blockers.length === 0 &&
      report.permission_granted === false && report.aio_release === false) return [];
  return report.blockers.length ? report.blockers : ['D0 前置证据不完整'];
}

function d0Status() {
  let raw;
  try {
    raw = execFileSync('python3', ['-B', 'af.py', 'status'], {
      cwd: root, encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'pipe']
    });
  } catch (err) {
    if (err.status !== 3) throw new Error('D0 未核实，请到 81 运行 python3 -B af.py status');
    raw = err.stdout;
  }
  const report = JSON.parse(raw);
  const reasons = d0Gate(report);
  console.log('D0', report.status, 'boot_id', report.host?.boot_id, '对照', report.replay?.run, 'DMA', report.matrix?.run);
  console.log('CH8', report.replay8?.run, '停机模拟', report.stop?.run);
  console.log('D0 启停及严格同步读', report.guard?.observed, report.guard?.passed, '/', report.guard?.required, report.guard?.run);
  if (report.matrix?.aio_risks?.length) console.log('AIO 未排空，禁止据此复测', report.matrix.aio_risks);
  if (reasons.length) console.log('D0 阻塞', reasons.join(' / '));
  return reasons;
}

const buildRoot = resolve(root, '../../build');
const physicalBaseline = 'af-sync-8t8r-300s-formal-20261216-01/8t8r_300s_formal1_multich_summary.json';
const physicalBaselineHash = '8cf7086c1b4f6e88af8faee6bbf76be6ccf01828961886eff61995faa1237c5c';

function shaFile(path) {
  return createHash('sha256').update(readFileSync(path)).digest('hex');
}

export function a3RecoveryBaseline(report) {
  const scope = report?.hardware_scope_note;
  const verify = report?.supervisor_summary?.verifier_summary;
  const banks = scope?.dac_banks_verified;
  return report?.mode === 'LIVE_BOARD' && report.status === 'PASS' && report.n_ch === 8 &&
    report.expected_frames === 24_000_000 && scope?.claims_full_physical_8t8r === true &&
    scope.physical_dac_banks === 8 && Array.isArray(banks) && banks.join(',') === '0,1,2,3,4,5,6,7' &&
    report.checks?.formal_a3_rf_signatures_ok === true && verify?.frames_good === 24_000_000 &&
    verify.complete_timestamps === 3_000_000 && verify.incomplete_timestamps === 0;
}

export function a3ShortGate(candidate, opts = {}) {
  const effBuildRoot = opts.buildRoot ?? buildRoot;
  const effRoot = opts.root ?? root;
  const target = opts.target ?? 'A3-60S';
  const fileUnder = (p, bases) => {
    try {
      const rp = realpathSync(resolve(effRoot, p));
      if (!bases.some(b => rp.startsWith(realpathSync(b) + sep))) return false;
      const st = statSync(rp);
      return st.isFile() && st.size > 0;
    } catch { return false; }
  };
  const buildFileOk = p => fileUnder(p, [effBuildRoot]);
  const anyKnownFileOk = p => fileUnder(p, [effBuildRoot, effRoot]);
  const reasons = [];
  if (!opts.skipBaseline) {
    const baseline = join(effBuildRoot, physicalBaseline);
    if (!buildFileOk(baseline) || shaFile(baseline) !== physicalBaselineHash ||
        !a3RecoveryBaseline(JSON.parse(readFileSync(baseline, 'utf8'))))
      reasons.push('物理 8T8R 300 秒对照缺失或变化');
  }
  if (!candidate) return [...reasons, '需要独立签核的候选构建目录'];
  const dir = resolve(candidate);
  const signoffPath = join(dir, 'a3-short-signoff.json');
  if (!buildFileOk(signoffPath) || !realpathSync(dir).startsWith(realpathSync(effBuildRoot) + sep))
    return [...reasons, '候选构建签核缺失'];
  const signoff = JSON.parse(readFileSync(signoffPath, 'utf8'));
  const validT510 = signoff.t510 === '0xAF510007' || signoff.t510 === '0xAF510008';
  const validScope = signoff.scope === 'A3_PHYSICAL_8T8R_60S' ||
    (signoff.t510 === '0xAF510008' && signoff.scope === 'A3_PHYSICAL_8T8R_300S');
  if (!validScope || signoff.vivado !== '2025.1' ||
      !validT510 || signoff.ku5p !== '0xAF000016' ||
      signoff.status !== 'OFFLINE_PASS' || signoff.wns_ns < 0 || signoff.whs_ns < 0 ||
      !Number.isFinite(signoff.wns_ns) || !Number.isFinite(signoff.whs_ns) ||
      typeof signoff.independent_review !== 'string' || !buildFileOk(signoff.independent_review))
    reasons.push('候选构建或独立验收未签核');
  if (target === 'A3-300S' && signoff.t510 !== '0xAF510008')
    reasons.push('A3-300S 预检要求已签核 0xAF510008 候选');
  const requiredArtifacts = [
    'source_snapshot.json', 't510_board_r4_8t8r_top.bit', 'checkpoints/post_route.dcp',
    'reports/timing.rpt', 'reports/route_status.rpt', 'reports/drc.rpt',
    'reports/cdc_details.rpt', 'reports/bus_skew.rpt', 'reports/check_timing.rpt',
    'field/bringup_t510.tcl', 'field/capture_60s.sh',
  ];
  if (signoff.t510 === '0xAF510008') requiredArtifacts.push('field/capture_300s.sh');
  const artifactKeys = new Set([...requiredArtifacts, ...Object.keys(signoff.artifacts || {})]);
  for (const rel of artifactKeys) {
    const path = join(dir, rel);
    if (!buildFileOk(path) || shaFile(path) !== signoff.artifacts?.[rel])
      reasons.push('候选产物缺失或变化 ' + rel);
  }
  const requiredHost = [
    'scripts/af_sync_multich.py', 'scripts/af_sync_diag.py',
    'scripts/af_dma_supervisor.py', 'scripts/ku5p_vio_check.py',
  ];
  const hostKeys = new Set([...requiredHost, ...Object.keys(signoff.host_sources || {})]);
  for (const rel of hostKeys) {
    const path = join(effRoot, rel);
    if (!anyKnownFileOk(path) || shaFile(path) !== signoff.host_sources?.[rel])
      reasons.push('主机验收代码变化 ' + rel);
  }
  if (signoff.t510 === '0xAF510008') {
    if (signoff.cdc_audit?.status !== 'PASS' || signoff.cdc_audit?.black_boxes !== 0)
      reasons.push('0xAF510008 CDC 路由签核未通过');
    const indEntries = Object.entries(signoff.independent_evidence || {});
    if (!indEntries.length) reasons.push('0xAF510008 独立证据哈希缺失');
    for (const [absPath, expHash] of indEntries) {
      if (!buildFileOk(absPath) || shaFile(absPath) !== expHash)
        reasons.push('独立证据缺失或变化 ' + absPath);
    }
    const depEntries = Object.entries(signoff.field_dependencies || {});
    const depKeys = depEntries.map(([k]) => k);
    for (const must of ['af_xdma_sync_read', 'af_a0_verify', 'ku5p_vio_helper.tcl', 'psu_init.tcl']) {
      if (!depKeys.some(k => k.endsWith('/' + must) || k === must))
        reasons.push('现场依赖哈希缺失 ' + must);
    }
    for (const [absPath, expHash] of depEntries) {
      if (!anyKnownFileOk(absPath) || shaFile(absPath) !== expHash)
        reasons.push('现场依赖缺失或变化 ' + absPath);
    }
  }
  return reasons;
}

function main(args) {
  const before = args[0] === '--before' ? args[1] : undefined;
  const a3Short = before === 'A3-60S' || before === 'A3-300S';
  const candidate = a3Short ? args[2] : undefined;
  if (args[0] === '--before') {
    if (args.length !== 2 && !(a3Short && args.length === 3))
      throw new Error('用法 node scripts/agent-brief.mjs --before LINK|CH1…CH8|A3-60S|A3-300S [构建目录]');
    args = [];
  }
  const verify = args.includes('--verify-origin');
  const stages = args.filter(a => a !== '--verify-origin');
  if (stages.length > 1 || stages.some(a => !/^(A[0-3]|B[0-2])$/.test(a)))
    throw new Error('用法 node scripts/agent-brief.mjs [A0|A1|A2|A3|B0|B1|B2] [--verify-origin]');
  const status = git(['status', '--short', '--untracked-files=all']);
  const branches = git(['branch', '-vv', '--no-color']);
  const log = git(['log', '-1', '--format=%H %s']);
  const head = log.split(' ')[0];
  const branch = git(['branch', '--show-current']);
  if (realpathSync(git(['rev-parse', '--show-toplevel'])) !== realpathSync(root))
    throw new Error('Git 根目录与项目入口不符');
  console.log('执行环境', hostname(), process.platform, root, new Date().toISOString());
  console.log('当前分支', branch || 'DETACHED', '\nHEAD', log, '\n本地跟踪信息（可能过期）\n' + branches);
  console.log('工作树（含未跟踪，不代表已上传）\n' + (status || '干净'));
  if (verify) {
    if (!branch) throw new Error('游离 HEAD 无目标分支');
    try {
      const ref = 'refs/heads/' + branch;
      const raw = git(['ls-remote', '--exit-code', '--refs', 'origin', ref], 15000);
      const result = remoteStatus(head, branch, raw);
      if (git(['rev-parse', 'HEAD']) !== head || git(['branch', '--show-current']) !== branch)
        throw new Error('核验期间本地基线变化');
      console.log('实时 origin', ref, result.sha, result.matches ? '提交一致' : '提交不一致');
      if (!result.matches) process.exitCode = 2;
      if (status) console.log('本地未提交差异不在本次 SHA 核验范围内。');
    } catch {
      console.error('远端未核实。检查网络、分支、权限及并发变化。');
      process.exitCode = 2;
    }
    if (!stages.length) return;
  }
  const docs = Object.fromEntries(['GEMINI.md', 'AGENTS.md', 'README.md', route, handoff, recovery].map(p => [p, read(p)]));
  if (!docs['README.md'].startsWith('# ApertureForge')) throw new Error('项目名不符');
  for (const [p, content] of Object.entries(docs)) {
    console.log(createHash('sha256').update(content).digest('hex').slice(0, 12), p);
  }
  const state = recoveryStatus(docs[recovery], a3Short ? 'CH2' : before);
  console.log('A 恢复清单', recovery, '\n' + state.lines.join('\n'));
  console.log('未完成项', state.pending.join(' ') || '无。另核 A1–A3，不能据此转段。');
  const current = currentHandoff(docs[handoff]);
  if (!current.includes(recovery)) throw new Error('请在最新交接中保留恢复清单链接 ' + recovery);
  console.log('D0 离线工具与分工见 docs/d0.zh-CN.md，先核对 81 实际工作区。');
  if (!before && process.platform === 'linux') {
    try { d0Status(); }
    catch (e) { console.log('D0 未核实，只允许离线工作', e.message); }
  }
  if (before) {
    console.log(current);
    const reasons = d0Status();
    const a3Reasons = a3Short ? a3ShortGate(candidate, { target: before }) : [];
    console.log('已检查清单、主机和离线对照，实板条件与授权由现场核实。');
    const blockers = [...state.blocked, ...(reasons.length ? ['D0'] : []), ...a3Reasons];
    if (blockers.length) {
      console.error('暂停 ' + before + '，前置缺项 ' + blockers.join(' / '));
      process.exitCode = 3;
    } else {
      console.log(before + ' 前置记录齐备。执行前仍须按任务书和电源规程复核现场。');
    }
    return;
  }
  if (stages.length) {
    const stage = stages[0];
    console.log(stageText(docs[route], stage));
    if (stage.startsWith('A') && stage !== 'A3') console.log(stageText(docs[route], 'A3'));
    console.log(current);
  } else {
    console.log(docs['GEMINI.md']);
    console.log('任务书摘要（完整条款见 ' + route + '）\n' + docs[route].split('\n').slice(0, 5).join('\n'));
    console.log(current);
    console.log('继续读 AGENTS.md 约束和末尾、当前任务书条款及原始证据。运行与硬件状态需在 81 另核。');
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { main(process.argv.slice(2)); }
  catch (err) {
    console.error('开工核查未完成。', err.cmd ? 'Git 读取失败，请核对工作树。' : err.message);
    process.exitCode = 1;
  }
}
