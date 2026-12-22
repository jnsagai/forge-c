"""Offline checks with synthetic findings and optional pinned evidence-summary.json."""
import copy, json, os, sys, tempfile, hashlib, unittest
from pathlib import Path
from swe3_rework_profile import run, CATALOG
source = Path('evidence-summary.json')

def sample_summary():
    if source.exists():
        return json.loads(source.read_text())
    return {'schema': 'forge-c/external-swe3-rework-review-evidence/1', 'predecessor': {'work_order': 'test-order', 'accepted_baseline': 'parent', 'native_handoff_receipt': 'test-receipt', 'files': {}, 'trials': [{'attempt': i, 'accepted': i == 2, 'parent': 'initial' if i <= 2 else 'parent', 'trial': 'parent' if i == 2 else 'trial-' + str(i), 'finding': 'items/EXAMPLE/IQ-05', 'closed': ['items/EXAMPLE/IQ-05']} for i in [1, 2, 3]]}}

class TestProfiler(unittest.TestCase):

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.s, self.h, self.c = [Path(d.name, n) for n in ('summary', 'handoff', 'catalog')]
        self.doc = sample_summary()
        p = self.doc['predecessor']
        self.cat = {'items': {}}
        self.rows = []
        for i in range(6):
            sid = f'X{i}'
            g, c = ('items', 'IQ-05')
            self.cat['items'][sid] = {'unit': 'U' if i < 4 else 'V', 'operation': f'op{i // 2}'}
            self.rows.append(dict(finding_id='/'.join([g, sid, c]), group=g, scope_id=sid, check=c, classification='TECHNICAL' if i != 4 else 'SAFETY', work_product='USPEC', action='split' if i != 3 else 'inspect', status='FINDING'))
        p.update(open_findings=6, mandatory_holds=6)
        self.hdoc = dict(phase='SWE.3', work_order=p['work_order'], baseline=p['accepted_baseline'], receipt_sha256=p['native_handoff_receipt'], open_findings=self.rows, holds=[r['finding_id'] for r in self.rows[:5]] + ['QUALIFIED_HARDWARE_DIVERGENCE'], files={})
        self.write()

    def write(self):

        def dump(p, o):
            p.write_text(json.dumps(o))
            return hashlib.sha256(p.read_bytes()).hexdigest()
        self.hdoc['files'][CATALOG] = dump(self.c, self.cat)
        self.doc['predecessor']['files']['offline_review.json'] = dump(self.h, self.hdoc)
        dump(self.s, self.doc)

    def test_summary(self):
        x = run(source if source.exists() else self.s)
        self.assertIsNone(x['inventory'])
        self.assertEqual((x['reported_findings'], x['reported_holds']), (612, 611) if source.exists() else (6, 6))
        self.assertEqual(x['trial_history']['accepted_attempts'], [2])

    def test_groups(self):
        x = run(self.s, self.h, self.c)['inventory']
        self.assertEqual((x['held_finding_ids'], x['finding_ids_outside_holds'], len(x['other_hold_ids'])), (5, 1, 1))
        self.assertEqual([r['count'] for r in x['buckets']], [5, 1])
        self.assertEqual(x['buckets'][0]['unit_breakdown'][0]['distinct_held_operations'], 2)
        self.assertEqual(x['buckets'][0]['distinct_action_texts'], 2)
        self.assertEqual(x['buckets'][1]['classification'], 'SAFETY')

    def test_no_catalog(self):
        self.assertEqual(run(self.s, self.h)['inventory']['buckets'][0]['without_unit_mapping'], 5)

    def invalid(self):
        self.assertRaises(ValueError, run, self.s, self.h, self.c)

    def test_duplicate(self):
        self.rows[1] = self.rows[0]
        self.write()
        self.invalid()

    def test_bad_hold(self):
        self.hdoc['holds'][1] = self.hdoc['holds'][0]
        self.write()
        self.invalid()

    def test_summary_digest(self):
        self.assertRaises(ValueError, run, self.s, summary_sha256='0' * 64)

    def test_handoff_digest(self):
        self.h.write_text(self.h.read_text() + ' ')
        self.invalid()

    def test_catalog_digest(self):
        self.c.write_text(self.c.read_text() + ' ')
        self.invalid()

    def test_wrong_parent(self):
        self.doc['predecessor']['trials'][2]['parent'] = 'stale'
        self.write()
        self.invalid()

    def test_wrong_receipt(self):
        self.hdoc['receipt_sha256'] = 'stale'
        self.write()
        self.invalid()

    def test_wrong_count(self):
        self.doc['predecessor']['open_findings'] = 10
        self.write()
        self.invalid()

    def test_wrong_baseline(self):
        self.hdoc['baseline'] = 'stale'
        self.write()
        self.invalid()

    def test_reorder(self):
        before = run(self.s, self.h, self.c)['inventory']
        self.rows.reverse()
        self.write()
        self.assertEqual(before, run(self.s, self.h, self.c)['inventory'])

    def test_missing_catalog_member(self):
        self.cat['items'].pop('X0')
        self.write()
        self.assertRaises(KeyError, run, self.s, self.h, self.c)

    def test_wrong_order(self):
        self.hdoc['work_order'] = 'stale'
        self.write()
        self.invalid()
if __name__ == '__main__':
    unittest.main()
