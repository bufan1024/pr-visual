import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { prepareComment, submitComment } from '../comment.mjs';

const base = 'a'.repeat(40), head = 'b'.repeat(40), repo = 'demo-org/sample', number = 17;
const anchor = { file: 'api.ts', side: 'new', line: 3 };
const issue = {
  id: 'F1', origin: 'introduced', verification: 'static', severity: 'P1',
  anchor, title: 'Retry', summary: 'Skips retries.', suggested_fix: 'Record success later.',
};
const report = {
  source_url: 'https://github.com/demo-org/sample/pull/17',
  revision: { repo, base, head, number, worktree: false },
  findings: [issue], files: [{ path: 'api.ts', rows: [
    { kind: 'add', new: 3 }, { kind: 'del', old: 2 }, { kind: 'context', old: 1, new: 1 },
  ] }],
};
const draft = prepareComment(report, 'F1');

function fakeGitHub() {
  const pr = { number, state: 'open', base: { sha: base, repo: { full_name: repo } }, head: { sha: head } };
  const writes = [];
  const profile = { login: 'reviewer' };
  function gh(endpoint, payload) {
    if (payload) {
      writes.push({ endpoint, payload });
      return { ...payload, id: 42 };
    }
    if (endpoint === 'user') return profile;
    assert.equal(endpoint, 'repos/demo-org/sample/pulls/17');
    return pr;
  }
  return { pr, writes, gh, profile };
}

test('one confirmed comment is pinned to the reviewed revision and line', async () => {
  const { gh, writes } = fakeGitHub();
  const url = await submitComment(draft, gh, (account, phrase) => {
    assert.equal(account, 'reviewer');
    assert.equal(phrase, 'POST demo-org/sample#17 bbbbbbbbbbbb');
    assert.equal(writes.length, 0);
    return true;
  });
  assert.equal(url, report.source_url + '#discussion_r42');
  assert.deepEqual(writes, [{
    endpoint: 'repos/demo-org/sample/pulls/17/comments',
    payload: { path: 'api.ts', commit_id: head, line: 3, side: 'RIGHT', body: draft.payload.body },
  }]);
  const old = { ...issue, anchor: { ...anchor, side: 'old', line: 2 } };
  assert.equal(prepareComment({ ...report, findings: [old] }, 'F1').payload.side, 'LEFT');
});

test('rejects local reports, unrelated or unverified issues and hidden terminal controls', () => {
  for (const diff of [
    { origin: 'existing' }, { origin: 'uncertain' }, { origin: 'dismissed' },
    { verification: 'unverified' }, { verification: 'reproduced' }, { verification: 'ci' },
    { anchor: { ...anchor, line: 1 } },
    { title: '\u001b[2J' }, { suggested_fix: '\u202eabc' },
  ]) assert.throws(() => prepareComment({ ...report, findings: [{ ...issue, ...diff }] }, 'F1'));
  assert.throws(() => prepareComment({ ...report, source_url: '' }, 'F1'));
  assert.throws(() => prepareComment({ ...report, revision: { ...report.revision, worktree: true } }, 'F1'));
});

test('cancel and post-confirmation changes cannot write', async () => {
  const missing = fakeGitHub();
  delete missing.profile.login;
  await assert.rejects(submitComment(draft, missing.gh, () => true), /account/);
  assert.deepEqual(missing.writes, []);
  for (const confirm of [
    () => false,
    ({ pr }) => { pr.state = 'closed'; return true; },
    ({ pr }) => { pr.head.sha = base; return true; },
    ({ pr }) => { pr.base.sha = head; return true; },
    ({ profile }) => { profile.login = 'different'; return true; },
  ]) {
    const fake = fakeGitHub();
    await assert.rejects(submitComment(draft, fake.gh, () => confirm(fake)));
    assert.deepEqual(fake.writes, []);
  }
});

test('an ambiguous write is not retried', async () => {
  const fake = fakeGitHub();
  const interrupted = (endpoint, payload) => {
    const result = fake.gh(endpoint, payload);
    if (payload) throw new Error('disconnected');
    return result;
  };
  await assert.rejects(submitComment(draft, interrupted, () => true), /uncertain/);
  assert.equal(fake.writes.length, 1);
});

test('the CLI previews offline and rejects piped confirmation before contacting GitHub', t => {
  const dir = mkdtempSync(join(tmpdir(), 'pr-visual-cli-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const root = join(import.meta.dirname, '..', '..');
  // Convert the local example into a synthetic PR snapshot. Never call real gh.
  const example = execFileSync('python3', ['-I', '-c', `
import json, sys
sys.path.insert(0, 'skills/pr-review/scripts')
from collect_diff import snapshot
with open('examples/refund.json', encoding='utf-8') as f:
    data = json.load(f)
data["revision"].update(repo="demo-org/sample", number=17, worktree=False)
data["source_url"] = "https://github.com/demo-org/sample/pull/17"
data["snapshot_id"] = snapshot(data["revision"], data["files"], data["original_title"], data["source_url"])["snapshot_id"]
print(json.dumps(data))`], { cwd: root });
  writeFileSync(join(dir, 'example.json'), example);
  writeFileSync(join(dir, 'gh'), '#!/bin/sh\ntouch called\nexit 1\n', { mode: 0o700 });
  const finding = JSON.parse(example).findings[0];
  const run = (...flags) => spawnSync(process.execPath, [
    join(import.meta.dirname, '..', 'publish.mjs'), '--reports-dir', dir, '--report-id', 'example', '--finding-id', finding.id,
    ...flags,
  ], {
    cwd: dir, encoding: 'utf8', input: 'POST demo-org/sample#17 bbbbbbbbbbbb\n',
    env: { ...process.env, PATH: dir + ':' + process.env.PATH },
  });
  const preview = run();
  assert.equal(preview.status, 0, preview.stderr);
  assert.ok(preview.stdout.includes(finding.title));
  assert.match(preview.stdout, /仅预览/);
  const piped = run('--publish');
  assert.equal(piped.status, 1);
  assert.match(piped.stderr, /interactive terminal/);
  assert.equal(existsSync(join(dir, 'called')), false);
});
