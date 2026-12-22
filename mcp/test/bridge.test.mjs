import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createBridge } from '../bridge.mjs';
import { selected } from '../../skills/pr-review/assets/follow-up.cjs';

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
const evidence = (review, scope) => selected('example', review, scope, true);

function assertAsk(text, question, ...locations) {
  assert.match(text, /只读/);
  assert.match(text, /勿修改.*发布/);
  assert.doesNotMatch(text, /\{\s*"[^"]+"\s*:|never forward/);
  for (const part of [question, 'example', report.snapshot_id, head.slice(0, 8), ...locations]) {
    assert.ok(text.includes(part), `Missing ${part} in ${text}`);
  }
}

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
  assert.doesNotMatch(preview, /首次成功|超时|timeout|relatedFindingIds/);
  assert.deepEqual(evidence(review, scope), {
    head, repo: undefined, snapshot: 'unique', reportId: 'example', scenarioId: 'success', mergeBase: base,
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
  assertAsk(messages[0].content[0].text, question, '正常', 'success', 'handler.go:18', 'handler.go:19');
});

test('scenario excerpts bound paths, anchors and text', () => {
  const changes = Array.from({ length: 5 }, (_, i) => ({ ...graphReport.changes[0], id: 'c' + i }));
  const review = { ...graphReport, changes, scenarios: [{ ...graphReport.scenarios[0],
    input: 'X'.repeat(2000), before_path: Array(40).fill('entry'), changes: changes.map(c => c.id) }] };
  const scope = { head, snapshot: 'unique', scenarioId: 'timeout' };
  const { scenario } = evidence(review, scope);
  assert.equal(scenario.input.length, 350);
  assert.equal(scenario.beforePath.length, 12);
  assert.equal(scenario.anchors.length, 6);
  assert.equal(scenario.truncated, true);
  const bridge = createBridge(host().app, 'example', review);
  assert.doesNotMatch(bridge.preview('ask', scope, '?'), /X{10}/);
});

test('a node follow-up includes only risks on the selected scenario', () => {
  const review = {
    ...graphReport,
    findings: [{ id: 'failure', severity: 'P1', origin: 'introduced', change: 'retry' }],
    scenarios: graphReport.scenarios.map(s => ({ ...s, findings: s.id === 'timeout' ? ['failure'] : [] })),
  };
  const bridge = createBridge(host().app, 'example', review);
  for (const scenarioId of ['success', 'timeout', undefined]) {
    const scope = { ...node, scenarioId, relatedFindingIds: ['untrusted'] };
    const expected = scenarioId === 'success' ? undefined : ['failure'];
    assert.deepEqual(evidence(review, scope).relatedFindingIds, expected);
    const text = bridge.preview('ask', scope, '核对路径');
    assert.equal(text.includes('failure'), !!expected);
    assert.doesNotMatch(text, /untrusted/);
  }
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
    assert.deepEqual(evidence(graphReport, scope), {
      ...location, repo: undefined, mergeBase: undefined, scenario: timeoutSummary,
      node: {
        label, status: nodeId === 'send' ? 'modified' : 'added', before: '失败即返回', after: '先重试',
        anchors: [oldAnchor, anchor],
      },
    });
    assert.equal(await bridge.request('ask', scope, '何时执行？'), 'accepted');
    assert.equal(messages.length, count + 1);
    assert.equal(messages.at(-1).content[0].text, preview);
    assertAsk(preview, '何时执行？', label, nodeId, mode === 'before' ? '改动前' : '改动后',
      'timeout', '超时', 'handler.go:18', 'handler.go:19');
    assert.match(preview, /\bretry\b/);
    assert.doesNotMatch(preview, /首次请求超时|首次成功|失败即返回|先重试|handler\.go:20/);
    assert.doesNotMatch(preview, mode === 'before' ? /retryAgain/ : /发起请求/);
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
  assert.deepEqual(evidence(graphReport, scope), { ...scope, reportId: 'example', repo: undefined,
    mergeBase: undefined, scenario: timeoutSummary,
    node: { label: '请求入口', status: 'unchanged', before: undefined, after: undefined, anchors: [] } });
  assertAsk(messages[0].content[0].text, '入口在哪里？', '请求入口', 'entry', 'timeout');
  assert.doesNotMatch(messages[0].content[0].text, /handler\.go|retry|发起请求/);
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
  const review = { ...graphReport,
    graph: { nodes: [{ ...graphReport.graph.nodes[1], label: long }] },
    changes: [{ ...graphReport.changes[0], before: long, after: long, anchors: [{ ...anchor, line: 999 }] }],
  };
  const { node: detail } = evidence(review, node);
  assert.equal(detail.label.length, 120);
  assert.equal(detail.before.length, 350);
  assert.equal(detail.after.length, 350);
  assert.deepEqual(detail.anchors, []);
  const preview = createBridge(app, 'example', review).preview('ask', node, 'test');
  assertAsk(preview, 'test', detail.label, 'send');
  assert.doesNotMatch(preview, /a{121}|handler\.go/);
});

test('a file-side selection preserves the displayed revision without inventing a line', async () => {
  const { app, messages, context } = host();
  const base = 'b'.repeat(40);
  const review = { ...graphReport, revision: { head, merge_base: base } };
  const bridge = createBridge(app, 'example', review);
  const scope = { head, snapshot: 'unique', file: anchor.file, side: 'old' };
  assert.equal(await bridge.context(scope), true);
  assert.deepEqual(readRef(context[0].content[0].text), { ...scope, reportId: 'example' });
  assert.equal(messages.length, 0);
  assert.equal(await bridge.request('ask', scope, '检查文件'), 'accepted');
  assert.deepEqual(evidence(review, scope), { ...scope, reportId: 'example', repo: undefined, mergeBase: base });
  assertAsk(messages[0].content[0].text, '检查文件', '改前', anchor.file);
  assert.doesNotMatch(messages[0].content[0].text, /handler\.go:\d|改后/);
  for (const bad of [{ line: 19 }, { side: 'all' }, { file: undefined }, { snapshot: 'stale' }]) {
    assert.equal(bridge.preview('ask', { ...scope, ...bad }, 'test'), undefined);
    assert.equal(await bridge.context({ ...scope, ...bad }), false);
  }
  const current = { ...scope, ...anchor };
  assert.equal(evidence(review, current).line, 19);
  assertAsk(bridge.preview('ask', current, '检查文件'), '检查文件', '改后', 'handler.go:19');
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
  assertAsk(messages[0].content[0].text, '这个问题在修改前是否存在？', 'f1', 'handler.go:19');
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
  app.updateModelContext = async () => undefined;
  assert.equal(await bridge.context(selection), false);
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

test('canSend checks current capabilities without sending and requests recheck at confirmation', async () => {
  const { bridge, app, messages, context } = host({ message: {} });
  for (const action of ['ask', 'fix', 'publish']) assert.equal(bridge.canSend(action), true);
  assert.equal(bridge.canSend('other'), false);
  app.getHostCapabilities = () => ({ updateModelContext: { text: {} } });
  assert.equal(await bridge.request('ask', selection, '?'), 'unsupported');
  assert.equal(bridge.canSend('ask'), false);
  app.getHostCapabilities = () => ({ message: { text: {} } });
  assert.equal(bridge.canSend('ask'), true);
  app.sendMessage = undefined;
  assert.equal(bridge.canSend('ask'), false);
  assert.equal(await bridge.request('ask', selection, '?'), 'unsupported');
  assert.equal(messages.length + context.length, 0);
});

test('legacy only handles questions and cannot bypass a failed capability check', async () => {
  const { app, messages, context } = host({});
  const legacy = [];
  const bridge = createBridge(app, 'example', report, {
    sendFollowUpMessage: async item => { legacy.push(item); },
  });
  assert.equal(bridge.canSend('ask'), true);
  assert.equal(bridge.canSend('fix'), false);
  assert.equal(bridge.canSend('publish'), false);
  assert.equal(await bridge.request('fix', selection, ''), 'unsupported');
  app.getHostCapabilities = () => { throw new Error('disconnected'); };
  assert.equal(bridge.canSend('ask'), false);
  assert.equal(await bridge.request('ask', selection, '?'), 'unsupported');
  assert.equal(await bridge.context(selection), false);
  assert.equal(messages.length + context.length + legacy.length, 0);
});

test('direct asks select one route and never resend after rejection or an uncertain result', async () => {
  const { app, messages } = host({ message: { text: {} }, experimental: { 'openai/message': {} } });
  const legacy = [];
  const openai = { sendFollowUpMessage: async input => { legacy.push(input); } };
  const review = {
    ...graphReport,
    revision: { head, repo: 'demo-org/sample', number: 17 },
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
  assert.deepEqual(evidence(review, node).relatedFindingIds, ['related']);
  assertAsk(messages[0].content[0].text, question, 'demo-org/sample', '#17', 'related', 'send', 'timeout');
  assert.doesNotMatch(messages[0].content[0].text, /ignored|other/);
  app.sendMessage = async () => ({ isError: true });
  assert.equal(await bridge.request('ask', node, question), 'rejected');
  app.sendMessage = async () => { throw new Error('timeout'); };
  assert.equal(await bridge.request('ask', node, question), 'unknown');
  app.sendMessage = async () => undefined;
  assert.equal(await bridge.request('ask', node, question), 'unknown');
  app.getHostCapabilities = () => ({ message: { image: {} } });
  assert.equal(bridge.canSend('ask'), false);
  assert.equal(await bridge.request('ask', node, question), 'unsupported');
  assert.equal(legacy.length, 0);
  app.getHostCapabilities = () => ({});
  assert.equal(await bridge.request('ask', node, question), 'accepted');
  assert.deepEqual(legacy, [{ prompt: bridge.preview('ask', node, question) }]);
});
