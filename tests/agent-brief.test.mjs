import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { currentHandoff, stageText, remoteStatus, recoveryStatus, d0Gate, a3RecoveryBaseline, a3ShortGate } from '../scripts/agent-brief.mjs';

test('brief uses only the current handoff, including nested headings', () => {
  const latest = '## 零、最新交接（今日）\n进度\n### 阻塞\n未完成';
  assert.equal(currentHandoff('# 项目\n' + latest + '\n## 历史\n已通过'), latest);
  assert.equal(currentHandoff('## 最新交接\n新的现场'), '## 最新交接\n新的现场');
  for (const stale of ['## 历史\n旧结论', '## 最新交接\n', '## 旧报告\n' + latest, latest + '\n' + latest]) {
    assert.throws(() => currentHandoff(stale));
  }
});

test('each milestone excerpt stops at the next task or section', () => {
  const plan = readFileSync(new URL('../docs/kids-continuous-milestones.zh-CN.md', import.meta.url), 'utf8');
  for (const key of ['A0', 'A1', 'A2', 'A3', 'B0', 'B1', 'B2']) {
    const text = stageText(plan, key);
    assert.ok(text.startsWith('### ' + key));
    assert.ok(text.split('\n').slice(1).join('').trim());
    assert.doesNotMatch(text, /\n##/);
  }
  assert.throws(() => stageText(plan, 'A4'));
});

test('only the named branch at the same commit counts as synchronized', () => {
  const sha = 'a'.repeat(40), ref = 'refs/heads/codex/test';
  const row = sha + '\t' + ref;
  assert.ok(remoteStatus(sha, 'codex/test', row).matches);
  assert.ok(!remoteStatus('b'.repeat(40), 'codex/test', row).matches);
  for (const invalid of ['', 'abc\t' + ref, row + '\n' + row, sha + '\trefs/heads/main']) {
    assert.throws(() => remoteStatus(sha, 'codex/test', invalid));
  }
});

const steps = ['BUILD', 'DATA', 'START', 'STOP', 'POWER', 'LINK',
  'CH1', 'CH2', 'CH3', 'CH4', 'CH5', 'CH6', 'CH7', 'CH8'];
function checklist(done = []) {
  return steps.map(id => done.includes(id)
    ? '- [x] ' + id + ' checked | 证据=reports/' + id + '.json'
    : '- [ ] ' + id + ' pending | 未测').join('\n');
}

test('real recovery plan is ordered and the unique current handoff links to it', () => {
  const doc = name => readFileSync(new URL('../' + name, import.meta.url), 'utf8').replaceAll('\r\n', '\n');
  assert.match(currentHandoff(doc('HANDOFF.zh-CN.md')), /docs\/a-recovery\.zh-CN\.md/);
  assert.equal(recoveryStatus(doc('docs/a-recovery.zh-CN.md'), undefined, () => true).lines.length, steps.length);
});

test('live steps require earlier evidence while offline work may proceed independently', () => {
  const ok = () => true;
  assert.deepEqual(recoveryStatus(checklist(['DATA']), 'LINK', ok).blocked, ['BUILD','START','STOP','POWER']);
  const ready4 = checklist(steps.slice(0, steps.indexOf('CH4')));
  assert.deepEqual(recoveryStatus(ready4, 'CH4', ok).blocked, []);
  assert.deepEqual(recoveryStatus(ready4, 'CH6', ok).blocked, ['CH4', 'CH5']);
  assert.deepEqual(recoveryStatus(checklist(steps), 'CH8', ok).pending, []);
  assert.throws(() => recoveryStatus(checklist(['CH5']), 'CH6', ok), /越级/);
});

test('unknown target, reordered or missing rows, and unsubstantiated checks fail closed', () => {
  const blank = checklist();
  const marked = checklist(['DATA']);
  assert.throws(() => recoveryStatus(blank, 'CH9'));
  assert.throws(() => recoveryStatus(blank.split('\n').reverse().join('\n')));
  assert.throws(() => recoveryStatus(blank.replace('BUILD', 'STOP')));
  assert.throws(() => recoveryStatus(blank.slice(blank.indexOf('\n'))));
  assert.throws(() => recoveryStatus(marked.replace('证据=', ''), 'LINK', () => true));
  assert.throws(() => recoveryStatus(marked, 'LINK', () => false), /非空证据/);
  assert.throws(() => recoveryStatus(marked.replace('reports/DATA.json', 'README.md')), /非空证据/);
});

test('D0 rejects missing, stale or busy evidence independently of checkboxes', () => {
  const ok = {scope: 'D0_HOST_AND_A0', blockers: [], status: 'PREFLIGHT_ONLY',
    guard: {observed: 'OFFLINE_PASS', run: 'guard', passed: 19, required: 19, blockers: []},
    aio_release: false, permission_granted: false, host: {status: 'HOST_IDLE'},
    stop: {observed: 'OFFLINE_PASS', run: 'stop'}, replay8: {observed: 'OFFLINE_PASS', run: '8'},
    matrix: {observed: 'OFFLINE_PASS', run: 'mock'}, replay: {observed: 'OFFLINE_PASS', run: 'frozen'}};
  assert.deepEqual(d0Gate(ok), []);
  assert.throws(() => d0Gate({status: 'PASS'}));
  for (const changes of [{blockers: ['exit_aio']}, {host: null}, {replay: {}}, {matrix: {}}, {stop: null}, {replay8: {}},
                         {permission_granted: true}, {status: 'BLOCKED'}, {aio_release: true}, {guard: null},
                         {guard: {...ok.guard, blockers: ['stale']}}, {guard: {...ok.guard, passed: 18}}, {guard: {...ok.guard, passed: 16, required: 16}},
                         {guard: {...ok.guard, observed: 'FAIL'}}, {guard: {...ok.guard, passed: 0, required: 0}}])
    assert.ok(d0Gate({...ok, ...changes}).length > 0);
});

test('the A3 recovery route requires physical eight-channel evidence at the 300-second reference', () => {
  const raw = {mode: 'LIVE_BOARD', status: 'PASS', n_ch: 8, expected_frames: 24_000_000,
    hardware_scope_note: {claims_full_physical_8t8r: true, physical_dac_banks: 8, dac_banks_verified: [0,1,2,3,4,5,6,7]},
    checks: {formal_a3_rf_signatures_ok: true},
    supervisor_summary: {verifier_summary: {frames_good: 24_000_000, complete_timestamps: 3_000_000, incomplete_timestamps: 0}}};
  assert.ok(a3RecoveryBaseline(raw));
  assert.ok(!a3RecoveryBaseline({...raw, mode: 'OFFLINE'}));
  assert.ok(!a3RecoveryBaseline({...raw, hardware_scope_note: {...raw.hardware_scope_note, physical_dac_banks: 2}}));
  assert.ok(!a3RecoveryBaseline({...raw, checks: {formal_a3_rf_signatures_ok: false}}));
  assert.ok(!a3RecoveryBaseline({...raw, supervisor_summary: {verifier_summary: {frames_good: 23_999_999}}}));
});

test('A3 formal preflight accepts signed-off 0xAF510007 and 0xAF510008 and rejects missing, wrong-version, or mutated hashes', () => {
  const base = mkdtempSync(join(tmpdir(), 'af-brief-signoff-'));
  try {
    const bRoot = join(base, 'build');
    const rRoot = join(base, 'repo');
    const cand7 = join(bRoot, 'cand07');
    const cand8 = join(bRoot, 'cand08');
    const deps = join(bRoot, 'deps');
    for (const d of [cand7, cand8, deps, join(rRoot, 'scripts')]) mkdirSync(d, { recursive: true });
    const sha = p => createHash('sha256').update(readFileSync(p)).digest('hex');
    const mk = (p, body) => { mkdirSync(join(p, '..'), { recursive: true }); writeFileSync(p, body); return sha(p); };

    const hostFiles = ['scripts/af_sync_multich.py', 'scripts/af_sync_diag.py', 'scripts/af_dma_supervisor.py', 'scripts/ku5p_vio_check.py'];
    const hostHashes = Object.fromEntries(hostFiles.map(rel => [rel, mk(join(rRoot, rel), '# ' + rel)]));

    const artBase = [
      'source_snapshot.json', 't510_board_r4_8t8r_top.bit', 'checkpoints/post_route.dcp',
      'reports/timing.rpt', 'reports/route_status.rpt', 'reports/drc.rpt',
      'reports/cdc_details.rpt', 'reports/bus_skew.rpt', 'reports/check_timing.rpt',
      'field/bringup_t510.tcl', 'field/capture_60s.sh',
    ];
    const rev7 = join(deps, 'review7.md');
    mk(rev7, '# review 0xAF510007');
    const art7 = Object.fromEntries(artBase.map(rel => [rel, mk(join(cand7, rel), 'v7:' + rel)]));
    writeFileSync(join(cand7, 'a3-short-signoff.json'), JSON.stringify({
      scope: 'A3_PHYSICAL_8T8R_60S', vivado: '2025.1', t510: '0xAF510007', ku5p: '0xAF000016',
      status: 'OFFLINE_PASS', wns_ns: 0.006, whs_ns: 0.006, independent_review: rev7,
      artifacts: art7, host_sources: hostHashes,
    }, null, 2));
    assert.deepEqual(a3ShortGate(cand7, { buildRoot: bRoot, root: rRoot, skipBaseline: true, target: 'A3-60S' }), []);
    assert.ok(a3ShortGate(cand7, { buildRoot: bRoot, root: rRoot, skipBaseline: true, target: 'A3-300S' }).length > 0);

    const rev8 = join(deps, 'review8.md');
    const aud8 = join(deps, 'audit8.log');
    const ind8 = { [rev8]: mk(rev8, '# review 0xAF510008'), [aud8]: mk(aud8, 'ROUTED_CDC_AUDIT_0XAF510008_PASS') };
    const depNames = ['af_xdma_sync_read', 'af_a0_verify', 'ku5p_vio_helper.tcl', 'psu_init.tcl'];
    const dep8 = Object.fromEntries(depNames.map(n => { const p = join(deps, n); return [p, mk(p, 'dep:' + n)]; }));
    const art8 = Object.fromEntries([...artBase, 'field/capture_300s.sh'].map(rel => [rel, mk(join(cand8, rel), 'v8:' + rel)]));
    const signoff8 = {
      scope: 'A3_PHYSICAL_8T8R_300S', vivado: '2025.1', t510: '0xAF510008', ku5p: '0xAF000016',
      status: 'OFFLINE_PASS', wns_ns: 0.004, whs_ns: 0.010, independent_review: rev8,
      cdc_audit: { status: 'PASS', black_boxes: 0 },
      artifacts: art8, host_sources: hostHashes, independent_evidence: ind8, field_dependencies: dep8,
    };
    writeFileSync(join(cand8, 'a3-short-signoff.json'), JSON.stringify(signoff8, null, 2));
    assert.deepEqual(a3ShortGate(cand8, { buildRoot: bRoot, root: rRoot, skipBaseline: true, target: 'A3-60S' }), []);
    assert.deepEqual(a3ShortGate(cand8, { buildRoot: bRoot, root: rRoot, skipBaseline: true, target: 'A3-300S' }), []);

    // Counterexample 1: missing signoff file
    const candNo = join(bRoot, 'cand_missing');
    mkdirSync(candNo, { recursive: true });
    assert.ok(a3ShortGate(candNo, { buildRoot: bRoot, root: rRoot, skipBaseline: true }).some(r => r.includes('签核缺失')));

    // Counterexample 2: wrong T510 version (0xAF510006 / 0xAF510009)
    writeFileSync(join(cand8, 'a3-short-signoff.json'), JSON.stringify({ ...signoff8, t510: '0xAF510009' }));
    assert.ok(a3ShortGate(cand8, { buildRoot: bRoot, root: rRoot, skipBaseline: true }).some(r => r.includes('未签核')));
    writeFileSync(join(cand8, 'a3-short-signoff.json'), JSON.stringify(signoff8, null, 2));

    // Counterexample 3: mutated bitstream hash
    writeFileSync(join(cand8, 't510_board_r4_8t8r_top.bit'), 'tampered');
    assert.ok(a3ShortGate(cand8, { buildRoot: bRoot, root: rRoot, skipBaseline: true }).some(r => r.includes('t510_board_r4_8t8r_top.bit')));
    writeFileSync(join(cand8, 't510_board_r4_8t8r_top.bit'), 'v8:t510_board_r4_8t8r_top.bit');

    // Counterexample 4: mutated host script hash
    writeFileSync(join(rRoot, 'scripts/af_sync_multich.py'), '# mutated');
    assert.ok(a3ShortGate(cand8, { buildRoot: bRoot, root: rRoot, skipBaseline: true }).some(r => r.includes('scripts/af_sync_multich.py')));
    writeFileSync(join(rRoot, 'scripts/af_sync_multich.py'), '# scripts/af_sync_multich.py');

    // Counterexample 5: mutated host binary dependency hash
    writeFileSync(join(deps, 'af_xdma_sync_read'), 'tampered-bin');
    assert.ok(a3ShortGate(cand8, { buildRoot: bRoot, root: rRoot, skipBaseline: true }).some(r => r.includes('af_xdma_sync_read')));
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
});
