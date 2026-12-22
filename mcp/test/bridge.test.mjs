import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createBridge } from '../bridge.mjs';

const head = 'a'.repeat(40);
const anchor = { file: 'handler.go', line: 19, side: 'new' };
const selection = { head, findingId: 'f1', payload: 'never forward' };
const report = {
  revision: { head }, snapshot_id: 'unique',
  files: [{ path: anchor.file, rows: [{ new: 19 }] }],
  findings: [{ id: 'f1', anchor, prompt: 'never forward' }],
};
function host(capabilities = { updateModelContext: { text: {} }, message: { text: {} } }) {
  const messages = [], context = [];
  const app = {
    getHostCapabilities: () => capabilities,
    sendMessage: async item => { messages.push(item); return {}; },
    updateModelContext: async item => { context.push(item); return {}; },
  };
  return { bridge: createBridge(app, 'example', report), messages, context, app };
}

test('selection only updates context, an explicit question starts a turn', async () => {
  const { bridge, messages, context } = host();
  assert.ok(await bridge.context(selection));
  assert.equal(messages.length, 0);
  const ref = JSON.parse(context[0].content[0].text.split('\n').at(-1));
  assert.deepEqual(ref, { head, reportId: 'example', snapshot: 'unique', findingId: 'f1', ...anchor });
  const preview = bridge.preview('ask', selection, '这个问题在修改前是否存在？');
  assert.equal(messages.length, 0);
  assert.ok(await bridge.request('ask', selection, '这个问题在修改前是否存在？'));
  assert.equal(messages[0].content[0].text, preview);
  assert.equal(messages.length, 1);
  assert.match(messages[0].content[0].text, /只读.*\n这个问题/);
  assert.doesNotMatch(JSON.stringify(messages), /never forward/);
});

test('unknown or stale selections and missing host features fall back safely', async () => {
  const { bridge, messages, context, app } = host();
  for (const invalid of [{ head: 'other' }, { findingId: 'missing' }, { ...anchor, line: 30 }]) {
    assert.equal(await bridge.request('ask', invalid, 'test'), false);
    assert.equal(await bridge.context(invalid), false);
  }
  assert.equal(messages.length, 0);
  assert.equal(context.length, 0);
  assert.equal(await host({}).bridge.request('ask', selection, 'test'), false);
  assert.equal(await host({ updateModelContext: { image: {} } }).bridge.context(selection), false);
  app.sendMessage = () => ({ isError: true });
  app.updateModelContext = () => { throw new Error('declined'); };
  assert.equal(await bridge.request('ask', selection, 'test'), false);
  assert.equal(await bridge.context(selection), false);
});

test('fix requests are explicit, scoped to one issue and ignore generated commands', async () => {
  const { bridge, messages, app } = host();
  assert.equal(await bridge.request('fix', {}, ''), false);
  assert.equal(await bridge.request('fix', { findingId: 'missing' }, ''), false);
  const dismissed = createBridge(app, 'example', {
    ...report, findings: [{ ...report.findings[0], origin: 'dismissed' }],
  });
  assert.equal(await dismissed.request('fix', selection, ''), false);
  assert.ok(await bridge.request('fix', selection, 'never forward'));
  assert.equal(messages.length, 1);
  const text = messages[0].content[0].text;
  assert.match(text, /最小修复/);
  assert.match(text, /勿提交/);
  assert.doesNotMatch(text, /never forward/);
  assert.equal(JSON.parse(text.split('\n').at(-1)).findingId, 'f1');
});

test('publish intent only requests a draft from the host', async () => {
  const { messages, app } = host();
  const pr = {
    ...report, source_url: 'https://github.com/demo-org/sample/pull/17',
    revision: { head, repo:'demo-org/sample', number:17, base:'b'.repeat(40) },
    findings: [{ ...report.findings[0], origin:'introduced' }],
  };
  const bridge = createBridge(app, 'example', pr);
  const old = createBridge(app, 'example', { ...pr, findings:[{ ...pr.findings[0], origin:'existing' }] });
  assert.equal(await old.request('publish', selection, ''), false);
  assert.equal(await bridge.request('publish', {}, ''), false);
  assert.ok(await bridge.request('publish', selection, 'never forward'));
  assert.equal(messages.length, 1);
  assert.match(messages[0].content[0].text, /草稿.*勿发布/);
  const ref = JSON.parse(messages[0].content[0].text.split('\n').at(-1));
  assert.equal(ref.number, 17);
  assert.equal(ref.base, pr.revision.base);
  assert.doesNotMatch(JSON.stringify(messages), /never forward/);
});
