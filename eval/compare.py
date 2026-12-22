"""Aggregate regression scores across independent runs without assigning missing labels."""
import argparse
from itertools import combinations
import json
from pathlib import Path
from statistics import median


def fraction(n, d):
    return dict(numerator=n, denominator=d, rate=round(n / d, 4) if d else None)


def summarize(runs):
    ids = set(runs[0]['cases'])
    if not ids or any(set(run['cases']) != ids for run in runs):
        raise ValueError('runs must cover the same non-empty set of cases')
    rows = [row for run in runs for row in run['cases'].values()]

    def rate(found, missing):
        n = sum(len(row[found]) for row in rows)
        return fraction(n, n + sum(len(row[missing]) for row in rows))

    # Manual verdicts may cover a subset. Never classify unmatched findings as false automatically.
    counts = dict(confirmed=0, false_positive=0, pending=0)
    for run in runs:
        for key, row in run['cases'].items():
            predictions = set(row['findings'].values()) | set(row['needs_adjudication'])
            decisions = run.get('adjudication', {}).get(key, {})
            if not decisions.keys() <= predictions or not set(decisions.values()) <= counts.keys():
                raise ValueError('unknown finding or manual verdict')
            for issue in predictions:
                counts[decisions.get(issue, 'pending')] += 1

    def consistency(field):
        scores = []
        for a, b in combinations(runs, 2):
            for key in ids:
                left, right = set(a['cases'][key][field]), set(b['cases'][key][field])
                if left or right:
                    scores.append(len(left & right) / len(left | right))
        return dict(pairs=len(scores), mean_jaccard=round(sum(scores)/len(scores), 4) if scores else None)

    checked = counts['confirmed'] + counts['false_positive']
    usage = {}
    for name in ('review_seconds', 'input_tokens', 'output_tokens', 'cost_usd', 'build_seconds'):
        values = [r['usage'][name] for r in rows if name in r.get('usage', {})]
        usage[name] = dict(samples=len(values), median=median(values) if values else None)
    return dict(runs=len(runs), cases_per_run=len(ids), known_finding_match=rate('findings','missed_known'),
                behavior_match=rate('behaviors','missing_behaviors'), fix_match=rate('verified_fixes','unconfirmed_fixes'),
                manual=counts, adjudicated_precision=fraction(counts['confirmed'], checked),
                false_discovery_share=fraction(counts['false_positive'], checked),
                finding_stability=consistency('findings'), behavior_stability=consistency('behaviors'), usage=usage)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('runs', nargs='+', type=Path)
    try:
        print(json.dumps(summarize([json.loads(p.read_text(encoding='utf8')) for p in cli.parse_args().runs]),
                         ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        cli.error(str(exc))
