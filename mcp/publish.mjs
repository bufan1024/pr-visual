import { execFileSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { createInterface } from 'node:readline/promises';
import { reportDirectory, readReview } from './reports.mjs';
import { prepareComment, submitComment } from './comment.mjs';

function gh(endpoint, payload) {
  const args = ['api', '--hostname', 'github.com', endpoint];
  if (payload) args.push('--method', 'POST', '--input', '-');
  const result = execFileSync('gh', args, {
    input: JSON.stringify(payload), encoding: 'utf8', timeout: 20_000,
    stdio: 'pipe', env: { ...process.env, GH_PROMPT_DISABLED: '1', GH_PAGER: 'cat' },
  });
  return JSON.parse(result);
}

async function confirm(account, phrase) {
  const reader = createInterface({ input: process.stdin, output: process.stdout });
  try {
    const answer = await reader.question('GitHub @' + account + ' 将立即发布一条行内评论。\n请输入 ' + phrase + ' 确认，其余输入取消。\n> ');
    return answer === phrase;
  } finally {
    reader.close();
  }
}

async function main() {
  const { values } = parseArgs({ options: {
    'reports-dir': { type: 'string' }, 'report-id': { type: 'string' },
    'finding-id': { type: 'string' }, publish: { type: 'boolean' },
  } });
  const dir = reportDirectory(values['reports-dir']);
  const report = readReview(dir, values['report-id']);
  const draft = prepareComment(report, values['finding-id']);
  const { path, line, side, body } = draft.payload;
  console.log([report.source_url, 'base ' + draft.base, 'head ' + draft.head, path + ':' + line + ' ' + side, '', body, ''].join('\n'));
  if (!values.publish) {
    console.log('仅预览，未联网。本人确认后可在终端附加 --publish。');
    return;
  }
  if (!process.stdin.isTTY || !process.stdout.isTTY) throw new Error('Publishing requires an interactive terminal.');
  console.log(await submitComment(draft, gh, confirm));
}

main().catch(error => {
  // Do not reflect subprocess stderr, tokens or untrusted report fragments.
  console.error(error.cmd ? 'Cannot validate report or read GitHub status.' : error.message);
  process.exitCode = 1;
});
