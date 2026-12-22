import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'eval'))
from compare import summarize


def run(found, missed, verdicts):
    return dict(adjudication={'case': verdicts}, cases={'case': dict(behaviors={}, missing_behaviors=[],
                findings=found, missed_known=missed, verified_fixes=[], unconfirmed_fixes=[],
                needs_adjudication=['extra'])})


class RunTest(unittest.TestCase):
    def test_empty_denominators_and_manual_verdicts(self):
        a = run({'bug':'a'}, [], {'a':'confirmed'})
        first = summarize([a])
        self.assertIsNone(first['finding_stability']['mean_jaccard'])
        self.assertIsNone(first['usage']['cost_usd']['median'])
        b = run({}, ['bug'], {'extra':'false_positive'})
        stats = summarize([a, b])
        self.assertEqual(stats['manual']['pending'], 1)
        self.assertEqual(stats['adjudicated_precision']['rate'], .5)
        self.assertEqual(stats['known_finding_match']['rate'], .5)
        self.assertEqual(stats['finding_stability']['mean_jaccard'], 0)
        self.assertIsNone(stats['behavior_match']['rate'])
        self.assertRaises(ValueError, summarize, [a, run({}, [], {'missing':'confirmed'})])
        self.assertRaises(ValueError, summarize, [a, {'cases': {}}])
