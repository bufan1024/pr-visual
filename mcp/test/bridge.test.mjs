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
  scenarios: [
    { id: 'timeout', title: '超时', input: '首次请求超时', before: '返回', after: '重试',
      changes: ['retry'], before_path: ['entry', 'send', 'abort'], after_path: ['entry', 'send', 'retryAgain'] },
    { id: 'success', title: '正常', input: '首次成功', before: '成功', after: '成功',
      changes: ['retry'], after_path: ['send'], prompt: 'never forward' },
  ],
};
const timeoutSummary = {
  title: '超时', input: '首次请求超时', before: '返回', after: '重试',
  beforePath: ['请求入口', '发起请求', '直接返回'], afterPath: ['请求入口', '发起请求', '重试'],
  anchors: [oldAnchor, anchor].map(a => ({ ...a, changeId: 'retry' })), truncated: false,
};
const node = { head, snapshot: 'unique', nodeId: 'send', mode: 'compare', scenarioId: 'timeout' };
const readRef = text => JSON.parse(text.split('\n').at(-1));

test('a scenario without findings shares only IDs until an explicit ask', async () => {
  const { app, context, messages } = host();
  const base = 'b'.repeat(40);
  const review = { ...graphReport, revision: { head, merge_base: base }, findings: [] };
  const bridge = createBridge(app, 'example', review);
  const scope = { head, snapshot: 'unique', scenarioId: 'success', scenario: 'never forward' };
  assert.ok(await bridge.context(scope));
  assert.deepEqual(readRef(context[0].content[0].text), {
    head, snapshot: 'unique', reportId: 'example', scenarioId: 'success',
  });
  const question = '哪一步发生变化？';
  const preview = bridge.preview('ask', scope, question);
  assert.doesNotMatch(preview, /never forward|首次请求超时|relatedFindingIds/);
  assert.deepEqual(readRef(preview), {
    head, snapshot: 'unique', reportId: 'example', scenarioId: 'success', mergeBase: base,
    scenario: { title: '正常', input: '首次成功', before: '成功', after: '成功',
      beforePath: [], afterPath: ['发起请求'], anchors: timeoutSummary.anchors, truncated: false },
  });
  for (const invalid of [{ head: 'other' }, { snapshot: 'stale' }, { snapshot: undefined },
    { scenarioId: 'missing' }, { findingId: 'f1' }, { changeId: 'other' }, { moduleId: 'other' }, anchor]) {
    assert.equal(await bridge.request('ask', { ...scope, ...invalid }, question), 'invalid');
  }
  assert.equal(messages.length, 0);
  assert.equal(await bridge.request('ask', scope, question), 'accepted');
  assert.equal(messages.length, 1);
  assert.equal(messages[0].content[0].text, preview);
});

test('scenario excerpts bound paths, anchors and text', () => {
  const changes = Array.from({ length: 5 }, (_, i) => ({ ...graphReport.changes[0], id: 'c' + i }));
  const review = { ...graphReport, changes, scenarios: [{ ...graphReport.scenarios[0],
    input: 'X'.repeat(2000), before_path: Array(40).fill('entry'), changes: changes.map(c => c.id) }] };
  const bridge = createBridge(host().app, 'example', review);
  const { scenario } = readRef(bridge.preview('ask', { head, snapshot: 'unique', scenarioId: 'timeout' }, '?'));
  assert.equal(scenario.input.length, 350);
  assert.equal(scenario.beforePath.length, 12);
  assert.equal(scenario.anchors.length, 6);
  assert.equal(scenario.truncated, true);
});

test('a node follow-up includes only risks on the selected scenario', () => {
  const review = {
    ...graphReport,
    findings: [{ id: 'failure', severity: 'P1', origin: 'introduced', change: 'retry' }],
    scenarios: graphReport.scenarios.map(s => ({ ...s, findings: s.id === 'timeout' ? ['failure'] : [] })),
  };
  const bridge = createBridge(host().app, 'example', review);
  const ids = scenarioId => readRef(bridge.preview('ask',
    { ...node, scenarioId, relatedFindingIds: ['untrusted'] }, '核对路径')).relatedFindingIds;
  assert.equal(ids('success'), undefined);
  assert.deepEqual(ids('timeout'), ['failure']);
  assert.deepEqual(ids(undefined), ['failure']);
});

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
    assert.deepEqual(readRef(preview), { ...location, scenario: timeoutSummary, node: {
      label, status: nodeId === 'send' ? 'modified' : 'added', before: '失败即返回', after: '先重试',
      anchors: [oldAnchor, anchor],
    } });
    assert.equal(await bridge.request('ask', scope, '何时执行？'), 'accepted');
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
  assert.equal(await bridge.request('ask', scope, '入口在哪里？'), 'accepted');
  assert.deepEqual(readRef(messages[0].content[0].text), { ...scope, reportId: 'example',
    scenario: timeoutSummary, node: { label: '请求入口', status: 'unchanged', anchors: [] } });
  const offline = createBridge(host({}).app, 'example', graphReport);
  assert.equal(offline.preview('ask', scope, '入口在哪里？'), messages[0].content[0].text);
  assert.equal(await offline.request('ask', scope, '入口在哪里？'), 'unsupported');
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
    assert.equal(await bridge.request('ask', scope, 'test'), 'invalid');
  }
  assert.equal(await bridge.request('fix', node, ''), 'invalid');
  assert.equal(await bridge.request('publish', node, ''), 'invalid');
  assert.equal(await bridge.request('ask', node, ' '.repeat(3)), 'invalid');
  assert.equal(await bridge.request('ask', node, 'x'.repeat(3001)), 'invalid');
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

test('a file-side selection preserves the displayed revision without inventing a line', async () => {
  const { app, messages, context } = host();
  const base = 'b'.repeat(40);
  const bridge = createBridge(app, 'example', { ...graphReport, revision: { head, merge_base: base } });
  const scope = { head, snapshot: 'unique', file: anchor.file, side: 'old' };
  assert.equal(await bridge.context(scope), true);
  assert.deepEqual(readRef(context[0].content[0].text), { ...scope, reportId: 'example' });
  assert.equal(messages.length, 0);
  assert.equal(await bridge.request('ask', scope, '检查改前'), 'accepted');
  assert.deepEqual(readRef(messages[0].content[0].text), { ...scope, reportId: 'example', mergeBase: base });
  for (const bad of [{ line: 19 }, { side: 'all' }, { file: undefined }, { snapshot: 'stale' }]) {
    assert.equal(bridge.preview('ask', { ...scope, ...bad }, 'test'), undefined);
    assert.equal(await bridge.context({ ...scope, ...bad }), false);
  }
  assert.equal(readRef(bridge.preview('ask', { ...scope, ...anchor }, '检查改后')).line, 19);
});

test('selection only updates context, an explicit question starts a turn', async () => {
  const { bridge, messages, context } = host();
  assert.ok(await bridge.context(selection));
  assert.equal(messages.length, 0);
  const ref = JSON.parse(context[0].content[0].text.split('\n').at(-1));
  assert.deepEqual(ref, { head, reportId: 'example', snapshot: 'unique', findingId: 'f1', ...anchor });
  const preview = bridge.preview('ask', selection, '这个问题在修改前是否存在？');
  assert.equal(messages.length, 0);
  assert.equal(await bridge.request('ask', selection, '这个问题在修改前是否存在？'), 'accepted');
  assert.equal(messages[0].content[0].text, preview);
  assert.equal(messages.length, 1);
  assert.match(messages[0].content[0].text, /只读.*\n这个问题/);
  assert.doesNotMatch(JSON.stringify(messages), /never forward/);
});

test('unknown or stale selections and missing host features fall back safely', async () => {
  const { bridge, messages, context, app } = host();
  for (const invalid of [{ head: 'other' }, { findingId: 'missing' }, { ...anchor, line: 30 }]) {
    assert.equal(await bridge.request('ask', invalid, 'test'), 'invalid');
    assert.equal(await bridge.context(invalid), false);
  }
  assert.equal(messages.length, 0);
  assert.equal(context.length, 0);
  assert.equal(await host({}).bridge.request('ask', selection, 'test'), 'unsupported');
  assert.equal(await host({ updateModelContext: { image: {} } }).bridge.context(selection), false);
  app.sendMessage = () => ({ isError: true });
  app.updateModelContext = () => { throw new Error('declined'); };
  assert.equal(await bridge.request('ask', selection, 'test'), 'rejected');
  assert.equal(await bridge.context(selection), false);
});

test('fix requests are explicit, scoped to one issue and ignore generated commands', async () => {
  const { bridge, messages, app } = host();
  assert.equal(await bridge.request('fix', {}, ''), 'invalid');
  assert.equal(await bridge.request('fix', { findingId: 'missing' }, ''), 'invalid');
  const dismissed = createBridge(app, 'example', {
    ...report, findings: [{ ...report.findings[0], origin: 'dismissed' }],
  });
  assert.equal(await dismissed.request('fix', selection, ''), 'invalid');
  assert.equal(await bridge.request('fix', selection, 'never forward'), 'accepted');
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
  assert.equal(await old.request('publish', selection, ''), 'invalid');
  assert.equal(await bridge.request('publish', {}, ''), 'invalid');
  assert.equal(await bridge.request('publish', selection, 'never forward'), 'accepted');
  assert.equal(messages.length, 1);
  assert.match(messages[0].content[0].text, /草稿.*勿发布/);
  const ref = JSON.parse(messages[0].content[0].text.split('\n').at(-1));
  assert.equal(ref.number, 17);
  assert.equal(ref.base, pr.revision.base);
  assert.doesNotMatch(JSON.stringify(messages), /never forward/);
});

test('direct asks select one route and never resend after rejection or an uncertain result', async () => {
  const { app, messages } = host({ message: { text: {} }, experimental: { 'openai/message': {} } });
  const legacy = [];
  const openai = { sendFollowUpMessage: async input => { legacy.push(input); } };
  const review = {
    ...graphReport,
    scenarios: [{ ...graphReport.scenarios[0], findings: ['related', 'ignored'] }],
    findings: [
      { id: 'related', change: 'retry', origin: 'uncertain', severity: 'P2' },
      { id: 'ignored', change: 'retry', origin: 'dismissed' },
      { id: 'other', change: 'another', origin: 'introduced' },
    ],
  };
  const bridge = createBridge(app, 'example', review, openai);
  const question = '第一次失败之后发生了什么？';
  assert.equal(await bridge.request('ask', node, question), 'accepted');
  assert.equal(messages.length, 1);
  assert.deepEqual(messages[0]._meta, { 'openai/message': { target: 'active', send: true } });
  assert.equal(messages[0].role, 'user');
  assert.deepEqual(readRef(messages[0].content[0].text).relatedFindingIds, ['related']);
  app.sendMessage = async () => ({ isError: true });
  assert.equal(await bridge.request('ask', node, question), 'rejected');
  app.sendMessage = async () => { throw new Error('timeout'); };
  assert.equal(await bridge.request('ask', node, question), 'unknown');
  app.sendMessage = async () => undefined;
  assert.equal(await bridge.request('ask', node, question), 'unknown');
  app.getHostCapabilities = () => ({ message: { image: {} } });
  assert.equal(await bridge.request('ask', node, question), 'unsupported');
  assert.equal(legacy.length, 0);
  app.getHostCapabilities = () => ({});
  assert.equal(await bridge.request('ask', node, question), 'accepted');
  assert.deepEqual(legacy, [{ prompt: bridge.preview('ask', node, question) }]);
});
