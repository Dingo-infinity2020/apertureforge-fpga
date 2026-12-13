import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { currentHandoff, stageText, remoteStatus } from '../scripts/agent-brief.mjs';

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
