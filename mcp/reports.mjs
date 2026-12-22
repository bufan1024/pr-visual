import { execFileSync } from 'node:child_process';
import { closeSync, constants, fstatSync, openSync, readFileSync, realpathSync, statSync } from 'node:fs';
import { isAbsolute, join, parse } from 'node:path';
import { fileURLToPath } from 'node:url';

export const reportId = /^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/;
const reviewScript = fileURLToPath(new URL('../skills/pr-review/scripts/review.py', import.meta.url));
const maxBytes = 16 * 1024 * 1024;

export function reportDirectory(path) {
  if (!path || !isAbsolute(path)) throw new Error('Supply --reports-dir /absolute/reports');
  const dir = realpathSync(path);
  if (dir === parse(dir).root || !statSync(dir).isDirectory()) throw new Error('Choose a dedicated report directory');
  return dir;
}

// The application shell always comes from this installation. Never load HTML
// or executable code from a review, a working tree or the reports directory.
export function viewer(args, input) {
  return execFileSync('python3', ['-I', reviewScript, ...args], {
    input, encoding: 'utf8', stdio: 'pipe', timeout: 20_000, maxBuffer: maxBytes,
  });
}

export function readReview(dir, id) {
  if (typeof id !== 'string' || !reportId.test(id)) throw new Error('Invalid report ID');
  const fd = openSync(join(dir, id + '.json'), constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const stat = fstatSync(fd);
    if (!stat.isFile() || stat.nlink !== 1) throw new Error('Invalid report file');
    if (stat.size > maxBytes) {
      throw Object.assign(new Error('Report exceeds 16 MiB. Open the local HTML.'), { code: 'REPORT_TOO_LARGE' });
    }
    const report = JSON.parse(viewer(['export', '--input', '-'], readFileSync(fd)));
    if (report.version !== 2 || !report.revision?.head || !Array.isArray(report.findings))
      throw new Error('Expected a validated v2 review');
    return report;
  } finally {
    closeSync(fd);
  }
}
