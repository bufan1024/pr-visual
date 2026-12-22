import { runInNewContext } from 'node:vm';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { copyFileSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { RESOURCE_MIME_TYPE } from '@modelcontextprotocol/ext-apps/server';
import { reportDirectory } from '../reports.mjs';

test('stdio serves one trusted app and a validated refund report', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'pr-visual-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  assert.throws(() => reportDirectory('.'));
  assert.throws(() => reportDirectory('/'));
  copyFileSync(new URL('../../examples/refund.json', import.meta.url), join(dir, 'refund.json'));
  writeFileSync(join(dir, 'invalid.json'), '{"title":"not-an-export"}');
  writeFileSync(join(dir, 'refund.html'), 'ARBITRARY HTML MUST NOT LOAD');
  symlinkSync(join(dir, 'refund.json'), join(dir, 'link.json'));

  const client = new Client({ name: 'smoke-test', version: '1' });
  t.after(() => client.close());
  await client.connect(new StdioClientTransport({
    command: process.execPath, args: [join(import.meta.dirname, '..', 'server.mjs'), '--reports-dir', dir],
    cwd: dir,
  }));
  const { tools } = await client.listTools();
  assert.deepEqual(tools.map(x => x.name).sort(), ['get_review_evidence', 'show_review', 'show_review_expanded']);
  assert.ok(tools.every(tool => tool.annotations.readOnlyHint));
  const meta = tools.find(tool => tool.name === 'show_review')._meta;
  assert.equal(meta['openai/ui'].preferredModelDisplayMode, 'inline');
  const uri = meta.ui.resourceUri;
  assert.match(uri, /^ui:\/\/pr-visual\//);
  const { contents: [resource] } = await client.readResource({ uri });
  assert.equal(resource.mimeType, RESOURCE_MIME_TYPE);
  assert.deepEqual(resource._meta.ui.availableDisplayModes, ['inline', 'fullscreen']);
  assert.deepEqual(resource._meta['openai/ui'], { availableDisplayModes: ['inline', 'fullscreen'], preferredDisplayMode: 'inline' });
  assert.ok(resource.text.includes("renderReview"));
  assert.ok(resource.text.includes("ui/initialize"));
  assert.ok(!/<!--MCP_BRIDGE-->|ARBITRARY HTML MUST NOT LOAD/.test(resource.text));
  const show = report_id => client.callTool({ name: 'show_review', arguments: { report_id } });
  const result = await show('refund');
  assert.ok(!result.isError, result.content[0]?.text);
  assert.match(result.content[0].text, /建议先修改/);
  assert.equal(result._meta.review.version, 2);
  assert.ok(result._meta.review.files.length);
  assert.equal(result.structuredContent.head, result._meta.review.revision.head);
  assert.equal(result.structuredContent.report_id, 'refund');
  assert.equal(result.structuredContent.files, undefined);
  await t.test('evidence is pinned to the report snapshot and excludes raw patch data', async () => {
    const source = result._meta.review;
    const finding = source.findings[0];
    const args = { report_id: 'refund', snapshot: result.structuredContent.snapshot, finding_id: finding.id };
    const evidence = overrides => client.callTool({ name: 'get_review_evidence', arguments: { ...args, ...overrides } });
    const response = await evidence();
    assert.ok(!response.isError);
    const item = response.structuredContent;
    assert.equal(item.finding_id, finding.id);
    assert.equal(item.snapshot, source.snapshot_id);
    assert.deepEqual(item.anchor, finding.anchor);
    assert.deepEqual(item.evidence, finding.evidence);
    assert.deepEqual(JSON.parse(response.content[0].text), item);
    assert.equal(response._meta, undefined);
    const legacy = structuredClone(source);
    legacy.findings[0].verification = 'reproduced';
    writeFileSync(join(dir, 'legacy.json'), JSON.stringify(legacy));
    assert.equal((await evidence({ report_id: 'legacy' })).structuredContent.verification, 'unverified');
    legacy.findings[0].check_id = 'retry-test';
    legacy.coverage.checks = [{ id: 'retry-test', test: 'TestRetry', revision: source.revision.head,
      result: 'Retry skipped', extra: 'never forward' }];
    writeFileSync(join(dir, 'checked.json'), JSON.stringify(legacy));
    const checked = (await evidence({ report_id: 'checked' })).structuredContent;
    assert.equal(checked.verification, 'reproduced');
    assert.deepEqual(checked.check, { test: 'TestRetry', result: 'Retry skipped', revision: source.revision.head });
    for (const overrides of [{ snapshot: '0'.repeat(64) }, { finding_id: 'missing' }, { report_id: '../refund' }]) {
      const error = await evidence(overrides);
      assert.equal(error.isError, true);
      assert.equal(error.structuredContent, undefined);
    }

    const modified = structuredClone(source);
    const changed = modified.findings[0];
    changed.prompt = changed.anchor.patch = 'PRIVATE PATCH';
    changed.summary = '\u001b\u202e' + 'x'.repeat(1200);
    changed.evidence.push('diff --git a/f b/f\nPRIVATE PATCH', ...Array(9).fill('y'.repeat(1000)));
    writeFileSync(join(dir, 'bounded.json'), JSON.stringify(modified));
    const bounded = await evidence({ report_id: 'bounded' });
    assert.doesNotMatch(JSON.stringify(bounded), /PRIVATE PATCH|"files"|"rows"|"patch"|"prompt"/);
    assert.ok(bounded.structuredContent.truncated);
    assert.equal(bounded.structuredContent.summary.length, 1000);
    assert.doesNotMatch(bounded.structuredContent.summary, /[\p{Cc}\p{Cf}]/u);
    assert.equal(bounded.structuredContent.evidence.length, 8);
    assert.ok(bounded.structuredContent.evidence.every(entry => entry.length <= 500));
  });
  const { host, methods, review, messages } = await openInHost(resource.text, result);
  const selection = { head: review.revision.head, findingId: review.findings[0].id };
  assert.equal(await host.context(selection), true);
  assert.equal(await host.request('ask', selection, 'Regression?'), 'accepted');
  assert.equal(await host.request('fix', selection, ''), 'accepted');
  assert.equal(await host.request('publish', selection, ''), 'invalid');
  assert.deepEqual(methods.slice(2), ['ui/update-model-context', 'ui/message', 'ui/message']);
  assert.equal(messages[0]._meta, undefined);
  await t.test('expanded view uses the same app and sends a single active-thread question over the SDK', async () => {
    const tool = tools.find(t => t.name === 'show_review_expanded');
    assert.equal(tool._meta['openai/ui'].preferredModelDisplayMode, 'fullscreen');
    const { contents: [expanded] } = await client.readResource({ uri: tool._meta.ui.resourceUri });
    assert.equal(expanded.text, resource.text);
    assert.equal(expanded._meta['openai/ui'].preferredDisplayMode, 'fullscreen');
    const opened = await client.callTool({ name: tool.name, arguments: { report_id: 'refund' } });
    assert.deepEqual(opened.structuredContent, result.structuredContent);
    const app = await openInHost(expanded.text, opened, 'fullscreen', { 'openai/message': {} });
    const chosen = { head: review.revision.head, snapshot: review.snapshot_id,
      nodeId: review.graph.nodes[0].id, mode: 'compare' };
    assert.equal(await app.host.context(chosen), true);
    assert.equal(app.messages.length, 0);
    assert.equal(await app.host.request('ask', chosen, '请解释'), 'accepted');
    assert.equal(app.messages.length, 1);
    const [message] = app.messages;
    assert.equal(message.role, 'user');
    assert.deepEqual(structuredClone(message._meta), { 'openai/message': { target: 'active', send: true } });
    assert.equal(message.content[0].text, app.host.preview('ask', chosen, '请解释'));
  });
  for (const id of ['missing', 'link', 'invalid', '../refund', 'refund.json', '/tmp/other']) {
    assert.equal((await show(id)).isError, true, id);
  }
});

// Run the actual bundled SDK under the offline viewer's no-eval constraint.
// Mock only the parent window and the renderer, not the App or its protocol.
async function openInHost(html, result, displayMode = 'inline', experimental = {}) {
  assert.ok(html.includes("script-src 'unsafe-inline'") && !html.includes("'unsafe-eval'"));
  const bridge = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)[1];
  const { promise, resolve, reject } = Promise.withResolvers();
  const methods = [];
  const messages = [];
  let inline;
  const classList = { toggle(name, enabled) { if (name === 'mcp-inline') inline = enabled; } };
  let receive;
  const reply = message => queueMicrotask(() => receive({
    source: window.parent, data: { jsonrpc: '2.0', ...message },
  }));
  const window = {
    renderReview: resolve,
    addEventListener(name, callback) { if (name === 'message') receive = callback; },
    removeEventListener() {},
    parent: {
      postMessage({ id, method, params }) {
        methods.push(method);
        if (method === 'ui/message') messages.push(params);
        if (method === 'ui/initialize') {
          reply({ id, result: {
            protocolVersion: params.protocolVersion, hostInfo: { name: 'test', version: '1' },
            hostCapabilities: { experimental, message: { text: {} }, updateModelContext: { text: {} } }, hostContext: { displayMode },
          } });
        } else if (method === 'ui/notifications/initialized') {
          reply({ method: 'ui/notifications/tool-result', params: result });
        } else if (id != null) reply({ id, result: {} });
      },
    },
  };
  runInNewContext(bridge, {
    window, document: { getElementById() { return {}; }, documentElement: { classList, style: {} }, body: {} },
    URL, TextEncoder, TextDecoder, AbortController, AbortSignal, CustomEvent, Event, EventTarget,
    ResizeObserver: class { observe() {} }, requestAnimationFrame() {},
    setTimeout, clearTimeout, queueMicrotask, structuredClone, crypto,
  }, { contextCodeGeneration: { strings: false, wasm: false } });
  const timer = setTimeout(() => reject(new Error('No report rendered')), 3000);
  const review = await promise.finally(() => clearTimeout(timer));
  assert.equal(inline, displayMode === 'inline');
  assert.equal(review.snapshot_id, result._meta.review.snapshot_id);
  assert.deepEqual(methods, ['ui/initialize', 'ui/notifications/initialized']);
  return { host: window.reviewHost, methods, review, messages };
}
