"""Feature 023: the forge-c-hi floor line turns conductor records into the floor page's shape (read-only)."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from hi_floor_line import floor, hall_id, parse_projects  # noqa: E402

NOW = time.time()


def ts(ago):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(NOW - ago))


def project(root: Path, events, active=None, open_points=()):
    (root / '.hi/runs/r1').mkdir(parents=True)
    (root / '.hi/project.json').write_text(json.dumps({
        'project_id': 'demo', 'profile': 'generic', 'integrity_level': 'HI-2', 'stages': ['sys-req', 'sw-req'],
        'roles': {'author': {'harness': 'claude-code', 'model': 'sonnet', 'model_family': 'claude'},
                  'inspector': {'harness': 'codex', 'model': 'gpt-6.1-terra', 'model_family': 'gpt'}}}))
    (root / '.hi/runs/r1/events.jsonl').write_text(''.join(json.dumps(dict(e, run_id='r1')) + '\n' for e in events))
    if active:
        (root / '.hi/active-role.json').write_text(json.dumps(dict(active, run_id='r1')))
    (root / 'hi/sys-req/inspection').mkdir(parents=True)
    (root / 'hi/sys-req/requirements.json').write_text(json.dumps({'items': [{}, {}], 'open_points': list(open_points)}))
    (root / 'hi/sys-req/inspection/item-r1.json').write_text(json.dumps({'findings': [
        {'target_id': 'SYS-A-001', 'severity': 'blocking'}, {'target_id': 'SYS-A-002', 'severity': 'major'},
        {'target_id': 'SYS-A-003', 'severity': 'blocking', 'blocked_by': 'OP-SYS-001'}]}))


START = [
    {'step': 'stage-start', 'stage': 'sys-req', 'ts': ts(600)},
    {'step': 'role', 'role': 'author', 'phase': 'create', 'stage': 'sys-req', 'duration_s': 300, 'ts': ts(300)},
    {'step': 'gate', 'stage': 'sys-req', 'verdict': 'PASS', 'gates': {'quality': 'PASS', 'trace': 'PASS'}, 'ts': ts(300)},
    {'step': 'role', 'role': 'inspector', 'phase': 'item', 'stage': 'sys-req', 'duration_s': 200, 'ts': ts(100)},
    {'step': 'findings', 'phase': 'item', 'round': 1, 'findings': 3, 'stage': 'sys-req', 'ts': ts(100)},
    {'step': 'role', 'role': 'author', 'phase': 'rework', 'round': 1, 'stage': 'sys-req', 'duration_s': 60, 'ts': ts(40)},
]


class HiFloorLine(unittest.TestCase):
    def test_running_rework_is_measured_per_item(self):
        with tempfile.TemporaryDirectory() as d:
            project(Path(d), START, active={'role': 'author', 'stage': 'sys-req', 'set_utc': ts(30)},
                    open_points=[{'id': 'OP-SYS-001', 'blocks': True}])
            f = floor(parse_projects([f'demo={d}']), now=NOW)
        self.assertEqual(f['schema'], 'forge-c/factory-floor/1')
        self.assertEqual([h['id'] for h in f['halls']], ['SYS.REQ', 'SW.REQ'])
        hall = f['halls'][0]
        self.assertEqual(hall['state'], 'working')
        cells = {c['id']: c for c in hall['cells']}
        # two rework findings without blocked_by; one item done, the second at work
        self.assertEqual(cells['author']['bar'], {'kind': 'measured', 'done': 1, 'total': 2,
                                                  'unit': 'items reworked (round 1)', 'sub': 'one item per call'})
        self.assertEqual(cells['author']['state'], 'rework')
        self.assertIn('Claude Sonnet', cells['author']['tag'])
        self.assertIn('gpt-6.1-terra', cells['inspector']['tag'])
        self.assertEqual(dict(cells['desk']['counters'])['blocking'], 1)
        self.assertEqual(f['orders'][0]['state'], 'RUNNING')
        self.assertEqual(f['orders'][0]['route'], {'SYS.REQ': 'run', 'SW.REQ': 'pending'})
        self.assertEqual(f['kpis']['station']['account_models'], {'author': 'Claude Sonnet', 'inspector': 'gpt-6.1-terra'})

    def test_blocked_and_interrupted_runs(self):
        blocked = START + [{'step': 'stage-end', 'stage': 'sys-req', 'outcome': 'BLOCKED', 'reason': 'open points',
                            'ts': ts(20)}]
        with tempfile.TemporaryDirectory() as d:
            project(Path(d), blocked)
            f = floor(parse_projects([f'demo={d}']), now=NOW)
        self.assertEqual(f['orders'][0]['state'], 'STOPPED')
        self.assertIn('BLOCKED in sys-req', f['orders'][0]['note'])
        self.assertEqual(f['orders'][0]['route']['SYS.REQ'], 'no')
        self.assertEqual(f['halls'][0]['stopped'], 1)
        with tempfile.TemporaryDirectory() as d:
            project(Path(d), START)  # no active role, last event 40 s ago: still between two roles
            self.assertEqual(floor(parse_projects([f'demo={d}']), now=NOW)['orders'][0]['state'], 'RUNNING')
            self.assertEqual(floor(parse_projects([f'demo={d}']), now=NOW + 3600)['orders'][0]['state'], 'STOPPED')

    def test_hall_ids_follow_page_hash_navigation(self):
        self.assertEqual(hall_id('sys-req'), 'SYS.REQ')
        self.assertEqual(hall_id('unit-verif'), 'UNIT.VERIF')


if __name__ == '__main__':
    unittest.main()


class AccessSwitch(unittest.TestCase):
    """Owner 2026-11-29: the floor's account/API switch drives the conductor's role bindings."""

    def test_station_shows_each_roles_switch_and_calls_by_access(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'p'
            root.mkdir()
            ev = [{'step': 'stage-start', 'stage': 'sys-req', 'ts': ts(600)},
                  {'step': 'role', 'role': 'author', 'phase': 'create', 'stage': 'sys-req', 'status': 'ok',
                   'harness': 'codex', 'model': 'gpt-6.2-sol', 'access': 'api', 'duration_s': 30, 'ts': ts(300)},
                  {'step': 'role', 'role': 'inspector', 'phase': 'item', 'stage': 'sys-req', 'status': 'ok',
                   'harness': 'claude-code', 'model': 'claude-opus-5-5', 'access': 'account', 'duration_s': 30,
                   'ts': ts(100)}]
            project(root, ev)
            modes = Path(d) / 'cloud-bridge'
            modes.mkdir()
            (modes / 'inspector-mode.json').write_text(json.dumps({'mode': 'api', 'since': '2026-11-29T09:00:00Z'}))
            pj = json.loads((root / '.hi/project.json').read_text())
            pj['roles'] = {
                'author': {'harness': 'codex', 'model': 'gpt-6.2-sol', 'model_family': 'gpt',
                           'mode_file': str(modes / 'inspector-mode.json'), 'modes': {'account': {}, 'api': {}}},
                'inspector': {'harness': 'claude-code', 'model': 'claude-opus-5-5', 'model_family': 'claude',
                              'mode_file': str(modes / 'claude-mode.json'), 'modes': {'account': {}, 'api': {}}}}
            (root / '.hi/project.json').write_text(json.dumps(pj))
            st = floor(parse_projects([f'FULLV={root}']), now=NOW)['kpis']['station']
            self.assertNotIn('account_models', st)        # the page shows the switch, not a fixed account tile
            self.assertEqual(st['inspector_mode']['mode'], 'api')       # OpenAI switch -> the GPT author
            self.assertEqual(st['claude_mode']['mode'], 'account')      # no file yet -> the default
            self.assertEqual(st['mode_rows']['inspector']['label'], 'GPT Sol 6.2 (author)')
            self.assertEqual(st['mode_rows']['claude']['label'], 'Claude Opus 5.5 (inspector)')
            by = {(m['model'], m['backend']): m['today'] for m in st['models']}
            self.assertEqual(by[('gpt-6.2-sol', 'openai')]['calls'], 1)
            self.assertEqual(by[('claude-opus-5-5', 'claude')]['account_calls'], 1)

    def test_without_modes_the_line_keeps_its_account_models(self):
        with tempfile.TemporaryDirectory() as d:
            project(Path(d), START)
            st = floor(parse_projects([f'RUN={d}']), now=NOW)['kpis']['station']
            self.assertEqual(st['account_models'], {'author': 'Claude Sonnet', 'inspector': 'gpt-6.1-terra'})


class SupervisorStation(unittest.TestCase):
    def test_the_line_supervisors_feed_becomes_the_floors_station(self):
        from hi_floor_line import supervisor_block
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'issues.json'
            self.assertEqual(supervisor_block(None, NOW)['reason'], 'NO_SUPERVISOR_ON_THIS_LINE')
            self.assertEqual(supervisor_block(str(p), NOW)['reason'], 'FEED_MISSING')
            issue = {'issue_id': 'SUP-0123456789', 'status': 'RECOVERING', 'class': 'INFRA', 'error_code': 'USAGE_LIMIT',
                     'wo': 'r1', 'phase': 'SWE.5'}
            p.write_text(json.dumps({'schema': 'forge-c/supervisor-issues/1', 'generated_at': ts(10),
                                     'supervisor': {'mode': 'PILOT'}, 'budgets': {}, 'issues': [issue]}))
            (Path(d) / 'issues.jsonl').write_text(json.dumps({'at': ts(10), 'event': 'OPENED', 'issue': issue}) + '\n')
            st = supervisor_block(str(p), NOW)
            self.assertTrue(st['available'])
            self.assertEqual(st['log'][0]['error_code'], 'USAGE_LIMIT')
            self.assertEqual(supervisor_block(str(p), NOW + 3600)['reason'], 'FEED_STALE')


class Cost(unittest.TestCase):
    def test_tokens_and_cost_per_model_and_access(self):
        import hi_floor_line as fl
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'p'
            root.mkdir()
            ev = [{'step': 'stage-start', 'stage': 'sys-req', 'ts': ts(600)},
                  {'step': 'role', 'role': 'inspector', 'stage': 'sys-req', 'status': 'ok', 'harness': 'claude-code',
                   'model': 'claude-opus-5-5', 'access': 'api', 'ts': ts(300),
                   'usage': {'prompt_tokens': 1000, 'cached_prompt_tokens': 400, 'completion_tokens': 50,
                             'cost_usd': 0.5, 'billing': 'api'}},
                  {'step': 'role', 'role': 'author', 'stage': 'sys-req', 'status': 'ok', 'harness': 'codex',
                   'model': 'gpt-6.2-sol', 'access': 'api', 'ts': ts(200),
                   'usage': {'prompt_tokens': 2_000_000, 'cached_prompt_tokens': 1_000_000, 'completion_tokens': 100_000,
                             'reasoning_tokens': 10, 'billing': 'api'}},
                  {'step': 'role', 'role': 'author', 'stage': 'sys-req', 'status': 'ok', 'harness': 'codex',
                   'model': 'gpt-6.2-sol', 'access': 'account', 'ts': ts(100),
                   'usage': {'prompt_tokens': 10, 'completion_tokens': 1, 'billing': 'account'}}]
            project(root, ev)
            modes = Path(d) / 'm'
            modes.mkdir()
            pj = json.loads((root / '.hi/project.json').read_text())
            pj['roles'] = {'author': {'harness': 'codex', 'model': 'gpt-6.2-sol', 'model_family': 'gpt',
                                      'mode_file': str(modes / 'inspector-mode.json'), 'modes': {'account': {}, 'api': {}}},
                           'inspector': {'harness': 'claude-code', 'model': 'claude-opus-5-5', 'model_family': 'claude',
                                         'mode_file': str(modes / 'claude-mode.json'), 'modes': {'account': {}, 'api': {}}}}
            (root / '.hi/project.json').write_text(json.dumps(pj))
            fl.PRICES.clear()
            st = floor(parse_projects([f'P={root}']), now=NOW)['kpis']['station']
            by = {(m['model'], m['backend']): m for m in st['models']}
            opus = by[('claude-opus-5-5', 'anthropic')]
            self.assertEqual((opus['today']['cost_usd'], opus['today']['prompt'], opus['priced']), (0.5, 1000, True))
            sol = by[('gpt-6.2-sol', 'openai')]
            self.assertEqual((sol['today']['cost_usd'], sol['priced']), (0.0, False))      # no price: none invented
            fl.PRICES.update({'gpt-6.2-sol': {'input': 2.0, 'cached': 0.5, 'output': 10.0, 'source': 'owner table'}})
            st = floor(parse_projects([f'P={root}']), now=NOW)['kpis']['station']
            sol = {(m['model'], m['backend']): m for m in st['models']}[('gpt-6.2-sol', 'openai')]
            self.assertEqual((sol['today']['cost_usd'], sol['price_source']), (3.5, 'owner table'))
            self.assertEqual(st['cost_today_usd'], 4.0)
            fl.PRICES.clear()
