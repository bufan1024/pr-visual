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
  assert.deepEqual(tools.map(x => x.name), ['show_review']);
  assert.equal(tools[0].annotations.readOnlyHint, true);
  const uri = tools[0]._meta.ui.resourceUri;
  assert.match(uri, /^ui:\/\/pr-visual\//);
  const { contents: [resource] } = await client.readResource({ uri });
  assert.equal(resource.mimeType, RESOURCE_MIME_TYPE);
  assert.ok(resource.text.includes("renderReview"));
  assert.ok(resource.text.includes("ui/initialize"));
  assert.ok(!/<!--MCP_BRIDGE-->|ARBITRARY HTML MUST NOT LOAD/.test(resource.text));
  const show = report_id => client.callTool({ name: 'show_review', arguments: { report_id } });
  const result = await show('refund');
  assert.ok(!result.isError, result.content[0]?.text);
  assert.equal(result._meta.review.version, 2);
  assert.ok(result._meta.review.files.length);
  assert.equal(result.structuredContent.head, result._meta.review.revision.head);
  assert.equal(result.structuredContent.report_id, 'refund');
  assert.equal(result.structuredContent.files, undefined);
  const { host, methods, review } = await openInHost(resource.text, result);
  const selection = { head: review.revision.head, findingId: review.findings[0].id };
  assert.equal(await host.context(selection), true);
  assert.equal(await host.request('ask', selection, 'Regression?'), true);
  assert.deepEqual(methods.slice(2), ['ui/update-model-context', 'ui/message']);
  for (const id of ['missing', 'link', 'invalid', '../refund', 'refund.json', '/tmp/other']) {
    assert.equal((await show(id)).isError, true, id);
  }
});

// Run the actual bundled SDK under the offline viewer's no-eval constraint.
// Mock only the parent window and the renderer, not the App or its protocol.
async function openInHost(html, result) {
  assert.ok(html.includes("script-src 'unsafe-inline'") && !html.includes("'unsafe-eval'"));
  const bridge = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)[1];
  const { promise, resolve, reject } = Promise.withResolvers();
  const methods = [];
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
        if (method === 'ui/initialize') {
          reply({ id, result: {
            protocolVersion: params.protocolVersion, hostInfo: { name: 'test', version: '1' },
            hostCapabilities: { message: { text: {} }, updateModelContext: { text: {} } }, hostContext: {},
          } });
        } else if (method === 'ui/notifications/initialized') {
          reply({ method: 'ui/notifications/tool-result', params: result });
        } else if (id != null) reply({ id, result: {} });
      },
    },
  };
  runInNewContext(bridge, {
    window, document: { getElementById() { return {}; }, documentElement: { style: {} }, body: {} },
    URL, TextEncoder, TextDecoder, AbortController, AbortSignal, CustomEvent, Event, EventTarget,
    ResizeObserver: class { observe() {} }, requestAnimationFrame() {},
    setTimeout, clearTimeout, queueMicrotask, structuredClone, crypto,
  }, { contextCodeGeneration: { strings: false, wasm: false } });
  const timer = setTimeout(() => reject(new Error('No report rendered')), 3000);
  const review = await promise.finally(() => clearTimeout(timer));
  assert.equal(review.snapshot_id, result._meta.review.snapshot_id);
  assert.deepEqual(methods, ['ui/initialize', 'ui/notifications/initialized']);
  return { host: window.reviewHost, methods, review };
}
