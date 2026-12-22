import { test } from 'node:test';
import assert from 'node:assert/strict';
import reviewVerdict from '../../skills/pr-review/assets/verdict.cjs';

function fixture() {
  return {
    coverage: { skipped: [], checks: [{ id: 'test', passed: true }] },
    files: [{ path: 'app.go', additions: 1 }],
    changes: [{ id: 'change', anchors: [{ file: 'app.go' }] }],
    scenarios: [{ id: 'retry', changes: ['change'], check_id: 'test', verification: 'reproduced' }],
    acceptance: [{ status: 'met', scenarios: ['retry'] }], findings: [],
  };
}

test('a clean report still needs acceptance, complete coverage and explicit passes', () => {
  assert.equal(reviewVerdict(fixture()).state, 'consider');
  for (const override of [
    { acceptance: [] }, { scenarios: [] }, { changes: [] },
    { acceptance: [{ status: 'met', scenarios: [] }] },
    ...['partial', 'unknown', 'unmet'].map(status => ({ acceptance: [{ status, scenarios: ['retry'] }] })),
    { coverage: { skipped: ['x'], checks: fixture().coverage.checks } },
    { files: [{ path: 'another.go', deletions: 1 }] },
    { coverage: { skipped: [], checks: [{ id: 'test' }] } },
    { coverage: { skipped: [], checks: [{ id: 'test', passed: false }] } },
    { coverage: { skipped: [], checks: [...fixture().coverage.checks, { id: 'extra', passed: false }] } },
    { scenarios: [{ id: 'retry', changes: ['change'], verification: 'static' }] },
    { incremental: { absent: [{ id: 'old' }] } },
    { findings: [{ origin: 'uncertain' }] }, { findings: [{ origin: 'existing' }] },
    { findings: [{ origin: 'introduced', severity: 'P1', verification: 'ci' }] },
  ]) {
    assert.equal(reviewVerdict({ ...fixture(), ...override }).state, 'manual', JSON.stringify(override));
  }
});

test('verified blockers take precedence and unresolved prior findings need a resolution', () => {
  const review = fixture();
  review.incremental = { absent: [{ id: 'old' }] };
  for (const proof of [{ verification: 'reproduced', check_id: 'test' },
    { verification: 'static', comparison: { baseline: 'a', head: 'b', countercheck: 'c' } }]) {
    review.findings = [{ origin: 'introduced', severity: 'P1', ...proof }];
    assert.equal(reviewVerdict(review).state, 'changes');
  }
  review.findings = [{ origin: 'dismissed' }];
  assert.equal(reviewVerdict(review).state, 'manual');
  review.coverage.checks.push({ id: 'legacy', resolves: ['old'] });
  assert.equal(reviewVerdict(review).state, 'manual');
  review.coverage.checks[1].passed = true;
  assert.equal(reviewVerdict(review).state, 'consider');
});
