// Read-only Gemini/Codex briefing. No fetch, index refresh, hardware access or writes.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, realpathSync } from 'node:fs';
import { hostname } from 'node:os';
import { join, resolve } from 'node:path';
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

function main(args) {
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
  const docs = Object.fromEntries(['GEMINI.md', 'AGENTS.md', 'README.md', route, handoff].map(p => [p, read(p)]));
  if (!docs['README.md'].startsWith('# ApertureForge')) throw new Error('项目名不符');
  for (const [p, content] of Object.entries(docs)) {
    console.log(createHash('sha256').update(content).digest('hex').slice(0, 12), p);
  }
  if (stages.length) {
    const stage = stages[0];
    console.log(stageText(docs[route], stage));
    if (stage.startsWith('A') && stage !== 'A3') console.log(stageText(docs[route], 'A3'));
    currentHandoff(docs[handoff]);
  } else {
    console.log(docs['GEMINI.md']);
    console.log('任务书摘要（完整条款见 ' + route + '）\n' + docs[route].split('\n').slice(0, 5).join('\n'));
    console.log(currentHandoff(docs[handoff]));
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
