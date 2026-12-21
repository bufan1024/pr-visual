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

const oldAnchor = { file: anchor.file, line: 18, side: 'old' };
const graphReport = {
  ...report,
  files: [{ path: anchor.file, rows: [{ old: 18, text: 'never forward' }, { new: 19 }, { new: 20 }] }],
  modules: [{ id: 'http' }],
  changes: [{
    id: 'retry', module: 'http', before: '失败即返回', after: '先重试', command: 'never forward',
    anchors: [oldAnchor, { ...anchor, command: 'never forward' }, { ...anchor, line: 20 }],
  }],
  graph: { nodes: [
    { id: 'entry', label: '请求入口', status: 'unchanged' },
    { id: 'send', label: '发起请求', status: 'modified', change: 'retry', prompt: 'never forward' },
    { id: 'retryAgain', label: '重试', status: 'added', change: 'retry' },
    { id: 'abort', label: '直接返回', status: 'removed', change: 'retry' },
  ] },
  scenarios: [{ id: 'timeout', changes: ['retry'], before_path: ['entry', 'send', 'abort'],
    after_path: ['entry', 'send', 'retryAgain'] }, { id: 'success', changes: ['retry'], after_path: ['send'] }],
};
const node = { head, snapshot: 'unique', nodeId: 'send', mode: 'compare', scenarioId: 'timeout' };
const readRef = text => JSON.parse(text.split('\n').at(-1));

test('nodes sharing a change have independent selection, preview and confirmed evidence', async () => {
  const { app, messages, context } = host();
  const bridge = createBridge(app, 'example', graphReport);
  for (const [nodeId, mode, label] of [['send', 'before', '发起请求'], ['retryAgain', 'after', '重试']]) {
    const scope = { ...node, nodeId, mode, node: { label: 'never forward' }, command: 'never forward' };
    const location = { ...node, nodeId, mode, reportId: 'example', moduleId: 'http', changeId: 'retry' };
    const count = messages.length;
    assert.ok(await bridge.context(scope));
    assert.deepEqual(readRef(context.at(-1).content[0].text), location);
    const preview = bridge.preview('ask', scope, '何时执行？');
    assert.equal(messages.length, count);
    assert.match(preview, /只读.*勿修改或发布/);
    assert.deepEqual(readRef(preview), { ...location, node: {
      label, status: nodeId === 'send' ? 'modified' : 'added', before: '失败即返回', after: '先重试',
      anchors: [oldAnchor, anchor],
    } });
    assert.ok(await bridge.request('ask', scope, '何时执行？'));
    assert.equal(messages.length, count + 1);
    assert.equal(messages.at(-1).content[0].text, preview);
  }
  assert.doesNotMatch(JSON.stringify({ messages, context }), /never forward/);
});

test('a context-only node can be queried without claiming another change or sending automatically', async () => {
  const { app, messages, context } = host();
  const bridge = createBridge(app, 'example', graphReport);
  const scope = { ...node, nodeId: 'entry' };
  assert.ok(await bridge.context(scope));
  assert.equal(messages.length, 0);
  assert.deepEqual(readRef(context[0].content[0].text), { ...scope, reportId: 'example' });
  assert.ok(await bridge.request('ask', scope, '入口在哪里？'));
  assert.deepEqual(readRef(messages[0].content[0].text), { ...scope, reportId: 'example',
    node: { label: '请求入口', status: 'unchanged', anchors: [] } });
  const offline = createBridge(host({}).app, 'example', graphReport);
  assert.equal(offline.preview('ask', scope, '入口在哪里？'), messages[0].content[0].text);
  assert.equal(await offline.request('ask', scope, '入口在哪里？'), false);
});

test('node selection rejects stale, unrelated or hidden references and non-read-only actions', async () => {
  const { app, messages, context } = host();
  const bridge = createBridge(app, 'example', graphReport);
  for (const invalid of [
    { nodeId: 'missing' }, { snapshot: 'other' }, { mode: 'unknown' }, { mode: undefined },
    { nodeId: 'retryAgain', mode: 'before' }, { nodeId: 'abort', mode: 'after' },
    { moduleId: 'other' }, { changeId: 'missing' }, { nodeId: 'entry', changeId: 'retry' },
    { nodeId: 'retryAgain', scenarioId: 'success' }, { scenarioId: 'missing' }, { findingId: 'f1' },
  ]) {
    const scope = { ...node, ...invalid };
    assert.equal(await bridge.context(scope), false);
    assert.equal(await bridge.request('ask', scope, 'test'), false);
  }
  assert.equal(await bridge.request('fix', node, ''), false);
  assert.equal(await bridge.request('publish', node, ''), false);
  assert.equal(await bridge.request('ask', node, ' '.repeat(3)), false);
  assert.equal(await bridge.request('ask', node, 'x'.repeat(3001)), false);
  assert.equal(messages.length + context.length, 0);
});

test('node preview limits report text and ignores anchors absent from the captured diff', () => {
  const { app } = host();
  const long = 'a'.repeat(4000);
  const bridge = createBridge(app, 'example', { ...graphReport,
    graph: { nodes: [{ ...graphReport.graph.nodes[1], label: long }] },
    changes: [{ ...graphReport.changes[0], before: long, after: long, anchors: [{ ...anchor, line: 999 }] }],
  });
  const { node: detail } = readRef(bridge.preview('ask', node, 'test'));
  assert.equal(detail.label.length, 120);
  assert.equal(detail.before.length, 350);
  assert.equal(detail.after.length, 350);
  assert.deepEqual(detail.anchors, []);
});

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
