"""Compare validated, pinned review reports with a human-maintained regression set."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'skills/pr-review/scripts'))
from validate_review import validate


def matches_revision(case, report):
    r = report['revision']
    if r.get('worktree') or any(r[k] != case[k] for k in ('base', 'merge_base', 'head')):
        return False
    if report['source_url']:
        return (r['repo'].lower(), r['number']) == (case['repo'].lower(), case['number'])
    return r['repo'] == case['repo'].split('/')[-1]


def overlaps(a, b):
    return (a['file'] == b['file'] and a['side'] == b['side']
            and a['line'] <= b.get('end_line', b['line']) and b['line'] <= a.get('end_line', a['line']))


def matched(expected, candidates):
    # A single generic statement must not be counted against multiple labels.
    result = {}
    for item in expected:
        for key, body, anchors in candidates:
            if key in result.values() or not any(overlaps(a, b) for a in item['anchors'] for b in anchors):
                continue
            if all(any(term.casefold() in body.casefold() for term in group) for group in item['terms']):
                result[item['id']] = key
                break
    return result


def assess(report, expected):
    changes = []
    for c in report['changes']:
        parts = [c['title'], c['before'], c['after']]
        for s in report.get('scenarios', []):
            if c['id'] in s['changes']:
                parts.extend([s['title'], s['input'], s['before'], s['after']])
        changes.append((c['id'], ' '.join(parts), c['anchors']))
    findings = [(f['id'], ' '.join([f['title'], f['summary'], *f['evidence']]), [f['anchor']])
                for f in report['findings'] if f['origin'] == 'introduced']
    behaviors = matched(expected['behaviors'], changes)
    detected = matched(expected['findings'], findings)
    return {
        'behaviors': behaviors,
        'missing_behaviors': [b['id'] for b in expected['behaviors'] if b['id'] not in behaviors],
        'findings': detected,
        'missed_known': [f['id'] for f in expected['findings'] if f['id'] not in detected],
        'needs_adjudication': [key for key, _, _ in findings if key not in detected.values()],
        'skipped_files': len(report['coverage']['skipped']),
        'usage': {**report['coverage'].get('usage', {}), **({'build_seconds': report['build_seconds']}
                                                       if 'build_seconds' in report else {})},
    }


def evaluate(paths):
    cases = json.loads((HERE / 'cases.json').read_text(encoding='utf8'))
    expected = json.loads((HERE / 'expected.json').read_text(encoding='utf8'))
    by_head, rows = {}, {}
    for path in paths:
        report = validate(json.loads(path.read_text(encoding='utf8')))
        case = next((c for c in cases if matches_revision(c, report)), None)
        if not case or case['id'] in rows:
            raise ValueError(f'{path.name}: unknown or duplicate case')
        key = case['id']
        rows[key] = assess(report, expected[key])
        by_head[case['head']] = key, report
    for key, report in by_head.values():
        prior_key, _ = by_head.get(report.get('incremental', {}).get('previous_head'), (None, None))
        resolved = {i for check in report['coverage'].get('checks', []) for i in check.get('resolves', [])}
        prior = rows.get(prior_key, {}).get('findings', {})
        rows[key]['verified_fixes'] = [i for i in expected[key]['resolved'] if prior.get(i) in resolved]
        rows[key]['unconfirmed_fixes'] = sorted(set(expected[key]['resolved']) - set(rows[key]['verified_fixes']))
    return {'cases': rows, 'not_run': sorted(set(expected) - set(rows))}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('reports', type=Path, nargs='+')
    try:
        print(json.dumps(evaluate(cli.parse_args().reports), indent=2, ensure_ascii=False))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        cli.error(str(exc))
