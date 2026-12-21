import { App } from '@modelcontextprotocol/ext-apps/app-with-deps';

import { createBridge } from './bridge.mjs';

const app = new App({ name: 'PR Visual', version: '0.3.1' }, {});
const notice = text => { document.getElementById('app').textContent = text; };

notice('正在加载审查结果…');
app.ontoolresult = result => {
  const data = result._meta?.review;
  if (result.isError || !data) {
    notice('宿主未提供完整报告，请打开本地 HTML。');
    return;
  }
  document.documentElement.classList.add('mcp-inline');
  window.reviewHost = createBridge(app, result.structuredContent?.report_id, data);
  window.renderReview(data);
};
app.ontoolcancelled = () => notice('已取消加载。');
app.connect().catch(() => notice('无法连接宿主，请打开本地 HTML。'));
