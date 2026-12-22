// Pure draft construction. The MCP server has no write tool.
export function prepareComment(review, findingId) {
  const { repo, number, head, base, worktree } = review.revision;
  if (worktree !== false || !/^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/.test(repo)
      || ['.', '..'].includes(repo.split('/')[1]) || !Number.isSafeInteger(number) || number < 1
      || review.source_url !== 'https://github.com/' + repo + '/pull/' + number
      || ![head, base].every(sha => /^[0-9a-f]{40}$/.test(sha))) {
    throw new Error('Only pinned github.com PR reports are eligible.');
  }
  const finding = review.findings.find(f => f.id === findingId);
  if (finding?.origin !== 'introduced' || !['static', 'reproduced', 'ci'].includes(finding.verification)) {
    throw new Error('Select a verified finding introduced by this PR.');
  }
  if (finding.verification !== 'static' && !review.coverage?.checks?.some(c =>
    c.id === finding.check_id && c.revision === head)) {
    throw new Error('Regenerate the report with the matching test or CI record.');
  }
  const { file, side, line } = finding.anchor;
  const entry = review.files.find(f => f.path === file);
  const kind = side === 'new' ? 'add' : 'del';
  if (!['old', 'new'].includes(side) || !Number.isSafeInteger(line) || line < 1
      || !entry?.rows.some(row => row[side] === line && row.kind === kind)) {
    throw new Error('A changed-line anchor is required.');
  }
  const body = [
    '**[' + finding.severity + '] ' + finding.title + '**', finding.summary,
    '**修复建议**\n\n' + finding.suggested_fix,
    '**验证方式**  ' + { static: '静态分析', reproduced: '已复现', ci: 'CI 证据' }[finding.verification],
  ].join('\n\n');
  // Keep the terminal preview faithful. Reject hidden terminal controls and
  // bidirectional display overrides instead of printing or posting them.
  if (/[\p{Cc}\p{Cf}]/u.test(file + body.replaceAll('\n', '')) || body.length > 65536) {
    throw new Error('Cannot safely display this comment. Check control characters and length.');
  }
  return {
    repo, number, head, base,
    payload: { body, path: file, line, side: side === 'new' ? 'RIGHT' : 'LEFT', commit_id: head },
  };
}

export async function submitComment(draft, gh, confirm) {
  const { repo, number, base, head, payload } = draft;
  const endpoint = 'repos/' + repo + '/pulls/' + number;
  const account = gh('user').login;
  if (typeof account !== 'string' || !/^[A-Za-z0-9-]+$/.test(account)) throw new Error('Invalid GitHub account');
  const phrase = 'POST ' + repo + '#' + number + ' ' + head.slice(0, 12);
  if (!await confirm(account, phrase)) throw new Error('Cancelled. Nothing posted.');

  if (gh('user').login !== account) throw new Error('Active GitHub account changed.');
  const pr = gh(endpoint);
  if (pr.state !== 'open' || pr.number !== number || pr.base.repo.full_name.toLowerCase() !== repo.toLowerCase()
      || pr.head.sha !== head || pr.base.sha !== base) {
    throw new Error('Pull request closed, moved or updated. Regenerate the report.');
  }

  // GitHub accepts a pinned commit, but the read and write aren't atomic.
  // Don't retry on an ambiguous write result.
  try {
    const posted = gh(endpoint + '/comments', payload);
    const url = 'https://github.com/' + repo + '/pull/' + number + '#discussion_r' + posted.id;
    if (!Number.isSafeInteger(posted.id) || posted.commit_id !== head || posted.path !== payload.path
        || posted.body !== payload.body) throw new Error('Unexpected GitHub response');
    return url;
  } catch {
    throw new Error('Comment status uncertain. Check GitHub before retrying.');
  }
}
