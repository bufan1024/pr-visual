import sys
from pathlib import Path
import unittest

from test_validation import fixture
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'eval'))
from score import assess, matches_revision


class ScoreTest(unittest.TestCase):
    def test_location_and_terms_required_and_no_double_credit(self):
        report = fixture()
        issue = report['findings'][0]
        target = dict(id='known', anchors=[dict(issue['anchor'])], terms=[['重试'], ['失败', '异常']])
        expected = dict(behaviors=[], findings=[target, dict(target, id='duplicate')])
        row = assess(report, expected)
        self.assertEqual(row['findings'], {'known': issue['id']})
        self.assertEqual(row['missed_known'], ['duplicate'])
        target['anchors'][0]['side'] = 'old'
        self.assertEqual(assess(report, expected)['needs_adjudication'], [issue['id']])
        issue['origin'] = 'uncertain'
        self.assertFalse(assess(report, expected)['needs_adjudication'])

    def test_revision_checks_all_shas_and_repo(self):
        report = fixture()
        case = {**report['revision'], 'repo': 'acme/' + report['revision']['repo'], 'number': 2}
        self.assertTrue(matches_revision(case, report))
        for name in ('base', 'merge_base', 'head', 'repo'):
            self.assertFalse(matches_revision({**case, name: 'wrong'}, report))
        report['revision']['worktree'] = True
        self.assertFalse(matches_revision(case, report))
