"""Private EXP-001 pacing change: preserve every non-latency stop and evidence binding."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, canonical, immutable_json, immutable_bytes


@pytest.fixture
def approved(tmp_path, monkeypatch):
    root = tmp_path / 'exact-private-root'
    root.mkdir(mode=0o700)
    root.chmod(0o700)  # parent mount may apply an inherited setgid bit
    (root / 'frozen-inputs').mkdir()
    tracked = root / 'code/evidence/egm-hierarchical-mape-k/exp001-replay/latency-exception-20261222.json'
    tracked.parent.mkdir(parents=True)
    monkeypatch.setattr(X, 'LATENCY_EXCEPTION_DECISION', tracked)
    registration = {'seal': 'a' * 64}
    registration_sha = hashlib.sha256(canonical(registration)).hexdigest()
    immutable_json(root / 'run/retrospective-registration.json', registration)
    frozen = {'seal': 'b' * 64, 'registration_sha256': registration_sha}
    monkeypatch.setattr(X, 'read_frozen_manifest', lambda r, verify_objects: frozen)
    decision = {'schema': X.LATENCY_EXCEPTION_SCHEMA, 'root': str(root), 'owner_approval_ref':'owner-test-fixture',
                'decision':'fixture only', 'prior_code':'c' * 40, 'registration_sha256': registration_sha,
                'population_seal': frozen['seal'], 'scope':'EXP001_PRODUCTION_LATENCY_ADVISORY_ONLY'}
    tracked.write_bytes(canonical(decision))
    immutable_json(root / 'run/code.json', {'commit': 'd' * 40})
    receipt={'schema': X.LATENCY_EXCEPTION_SCHEMA, 'root':str(root), 'r_code':'d' * 40,
             'decision_sha256': hashlib.sha256(tracked.read_bytes()).hexdigest()}
    immutable_json(root / 'run/latency-exception.json', receipt)
    return root, tracked, frozen


def test_exact_receipt_and_missing_default(approved, tmp_path):
    root, _, _ = approved
    assert X.approved_latency_exception(root)
    assert X.approved_latency_exception(tmp_path / 'different') is None
    (root / 'run/latency-exception.json').unlink()
    with pytest.raises(Refused, match='LATENCY_EXCEPTION_INVALID'):
        X.approved_latency_exception(root)


@pytest.mark.parametrize('which', ['code', 'registration', 'frozen', 'receipt-mode', 'decision', 'receipt-link', 'root-link'])
def test_exception_binding_refuses_changes(approved, tmp_path, which):
    root, tracked, frozen = approved
    if which == 'root-link':
        link = tmp_path / 'alias'; link.symlink_to(root, target_is_directory=True)
        with pytest.raises(Refused, match='LATENCY_EXCEPTION_INVALID'):
            X.approved_latency_exception(link)
        return
    if which == 'frozen':
        frozen['seal']='f' * 64
    elif which == 'receipt-mode':
        (root / 'run/latency-exception.json').chmod(0o600)
    elif which == 'receipt-link':
        receipt = root / 'run/latency-exception.json'; receipt.rename(root / 'run/original')
        receipt.symlink_to(root / 'run/original')
    elif which == 'decision':
        tracked.write_bytes(tracked.read_bytes()+b' ')
    else:
        path = root / ('run/code.json' if which == 'code' else 'run/retrospective-registration.json')
        path.unlink(); immutable_json(path, {'commit':'e' * 40} if which == 'code' else {'seal':'e'*64})
    with pytest.raises(Refused, match='LATENCY_EXCEPTION_INVALID'):
        X.approved_latency_exception(root)


class Monitor:
    order = 'fixture'
    sample_at = None
    pause_reason = None
    def __call__(self):
        return {('swe3-inspector','inspect'):100.0}, {('swe3-inspector','inspect'):[150.0]}


def test_only_slow_latency_is_advisory(approved, monkeypatch):
    root, _, _ = approved
    monitor = Monitor()
    guard=X.PreSendGuard(root, pids=lambda:[], monitor=monitor)
    monkeypatch.setattr(guard, 'memory_events', lambda:{'high':0,'max':0})
    monkeypatch.setattr(guard, 'memory_full_avg60', lambda:0.0)
    monkeypatch.setattr(X, 'guard_services_inactive', lambda run:True)
    monkeypatch.setattr(guard, 'confinement', lambda:None)
    assert guard.check() == []
    record = X.immutable_record(root / 'monitor/latency-advisory-1.json')
    assert record['raw_reasons'] == ['PRODUCTION_SLOWER:swe3-inspector|inspect']
    assert record['blocking_reasons'] == []
    assert record['metrics'] == [{'role':'swe3-inspector','kind':'inspect','baseline_ms':100.0,'recent_median_ms':150.0,'recent_count':1}]
    assert guard.check() == []
    assert len(list((root / 'monitor').glob('latency-advisory-*.json'))) == 1
    monitor.pause_reason='PRODUCTION_SUCCESSOR_REBASELINE'
    monkeypatch.setattr(guard, 'memory_events', lambda:{'high':1,'max':1})
    monkeypatch.setattr(guard, 'memory_full_avg60', lambda:6.0)
    monkeypatch.setattr(X, 'guard_services_inactive', lambda run:False)
    assert set(guard.check()) == {'PRODUCTION_SUCCESSOR_REBASELINE','MEMORY_PRESSURE','MEMORY_HIGH_EVENTS','MEMORY_MAX_EVENTS','GUARD_SERVICE_ACTIVE'}
    def fail():
        raise X.RetireLifetime('CPU_CONFINEMENT_VIOLATED')
    monkeypatch.setattr(guard, 'confinement', fail)
    with pytest.raises(X.RetireLifetime):
        guard.check()


def test_non_latency_cooldown_does_not_change(approved, monkeypatch):
    root, _, _ = approved
    monitor = Monitor()
    monitor.pause_reason = 'PRODUCTION_SUCCESSOR_REBASELINE'
    guard=X.PreSendGuard(root, pids=lambda:[], monitor=monitor)
    monkeypatch.setattr(guard, 'confinement', lambda:None)
    monkeypatch.setattr(guard, 'memory_full_avg60', lambda:0.0)
    monkeypatch.setattr(X, 'guard_services_inactive', lambda run:True)
    now = [0.0]
    pacer=X.Pacer(guard, clock=lambda:now[0])
    assert not pacer.ready()
    monitor.pause_reason=None
    now[0] = 100.0
    assert not pacer.ready()
    now[0] = 100.0 + X.RESUME_QUIET_S - 1
    assert not pacer.ready()
    now[0] += 1
    assert pacer.ready()


def native_monitor(root):
    from datetime import datetime, timezone
    lane = root / 'fixture-lane'
    state = root / 'fixture-state'
    commands = lane / 'worker/commands'; commands.mkdir(parents=True)
    order = 'WO-F014-SWE3-MODULE-20261222-1'
    detail = state / 'workorders' / order / 'detailed-design'; detail.mkdir(parents=True)
    immutable_json(commands / '01.json', {'work_order':order})
    immutable_json(detail / 'status.json', {'work_order':order,'state':'RUNNING'})
    monitor=X.CurrentProductionMonitor(lane,state,now=lambda:datetime(2026,12,22,tzinfo=timezone.utc))
    return monitor, detail


def test_active_successor_latency_baseline_is_advisory_but_resource_stops_still_block(approved, monkeypatch):
    root, _, _ = approved
    monitor, detail = native_monitor(root)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    assert guard.check()==[]
    observation=X.immutable_record(root/'monitor/latency-advisory-1.json')
    assert observation['raw_reasons']==['PRODUCTION_BASELINE_UNAVAILABLE']
    assert observation['blocking_reasons']==[] and observation['metrics']==[]
    assert observation['order']==monitor.order
    monkeypatch.setattr(guard,'memory_events',lambda:{'high':1,'max':1})
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:7.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:False)
    assert set(guard.check())=={'MEMORY_PRESSURE','MEMORY_HIGH_EVENTS','MEMORY_MAX_EVENTS','GUARD_SERVICE_ACTIVE'}
    # A terminal or missing native order is never a latency-only condition.
    immutable_json(detail/'offline_gap.json',{'package_status':'BLOCKED'})
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    assert guard.check()==['PRODUCTION_ORDER_UNAVAILABLE']


def test_latency_advisory_preserves_monitor_incomplete_and_order_change(approved, monkeypatch):
    root, _, _ = approved
    monitor, detail = native_monitor(root)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    current=monitor.active_order()
    observations=iter([current, ('WO-CHANGED-2',detail)])
    monkeypatch.setattr(monitor,'active_order',lambda:next(observations))
    assert guard.check()==['PRODUCTION_ORDER_CHANGED_DURING_OBSERVATION']
    monkeypatch.setattr(monitor,'active_order',lambda:current)
    def corrupt(*args,**kwargs): raise Refused('PRODUCTION_MONITOR_INCOMPLETE')
    monkeypatch.setattr(X,'production_monitor',corrupt)
    assert guard.check()==['PRODUCTION_MONITOR_INCOMPLETE']


def test_active_successor_without_private_approval_keeps_pause(tmp_path, monkeypatch):
    monitor, _ = native_monitor(tmp_path)
    guard=X.PreSendGuard(tmp_path,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    monkeypatch.setattr(X,'approved_latency_exception',lambda root:None)
    assert guard.check()==['PRODUCTION_BASELINE_UNAVAILABLE']


def test_monitor_corruption_during_empty_baseline_remains_blocking(approved, monkeypatch):
    root, _, _ = approved
    monitor, detail = native_monitor(root)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    assert guard.check()==[]
    path=detail/'tasks/t/x.visit-1.json'; path.parent.mkdir(parents=True); path.write_text('broken note')
    from datetime import timedelta
    now=monitor.now(); monitor.now=lambda:now+timedelta(seconds=X.MONITOR_INTERVAL_S+1)
    assert guard.check()==['PRODUCTION_MONITOR_INCOMPLETE']


def test_unresolved_physical_pause_reestablishes_quiet_interval_after_restart(approved, monkeypatch):
    root, _, _ = approved
    monitor, _ = native_monitor(root)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    immutable_json(root/'monitor/pause-1.json',{'at':'2026-12-22T00:00:00Z','reasons':['MEMORY_PRESSURE'],'memory_events':{'high':0,'max':0}})
    now=[0.0]; pacer=X.Pacer(guard,clock=lambda:now[0])
    assert not pacer.ready()
    now[0]=X.RESUME_QUIET_S-1
    assert not pacer.ready()
    now[0]+=1
    assert pacer.ready()
    restarted=X.Pacer(guard,clock=lambda:now[0])
    assert restarted.ready()


def test_old_latency_collection_pause_does_not_require_new_quiet_period(approved, monkeypatch):
    root, _, _ = approved
    monitor, _ = native_monitor(root)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    immutable_json(root/'monitor/pause-1.json',{'at':'2026-12-22T00:00:00Z','reasons':['PRODUCTION_SUCCESSOR_REBASELINE'],'memory_events':{'high':0,'max':0}})
    assert X.Pacer(guard,clock=lambda:0.0).ready()


@pytest.mark.parametrize('bad', [{'wall_ms':'invalid'}, {'role':None}, {'task':None}, {'wall_ms':float('nan')}, {'wall_ms':-1}])
def test_invalid_latency_record_never_counts_as_empty_baseline(approved, monkeypatch, bad):
    root, _, _ = approved
    monitor, detail = native_monitor(root)
    record={'at':'2026-12-22T00:00:00Z','role':'swe3-inspector','task':'inspect-one','wall_ms':None,**bad}
    path=detail/'tasks/t/x.visit-1.json'; path.parent.mkdir(parents=True)
    import json
    path.write_text(json.dumps(record))
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    assert guard.check()==['PRODUCTION_MONITOR_INCOMPLETE']


def test_unreadable_task_inventory_remains_blocking(approved, monkeypatch):
    root, _, _ = approved
    monitor, detail = native_monitor(root)
    directory=detail/'tasks'; directory.mkdir()
    enumerate_directory=Path.iterdir
    def refused(path):
        if path==directory:raise PermissionError('native task directory unreadable')
        return enumerate_directory(path)
    monkeypatch.setattr(Path,'iterdir',refused)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    assert guard.check()==['PRODUCTION_MONITOR_INCOMPLETE']


def test_third_order_observation_persists_actual_hard_pause_across_restart(approved, monkeypatch):
    root, _, _ = approved
    monitor, detail = native_monitor(root)
    guard=X.PreSendGuard(root,pids=lambda:[],monitor=monitor)
    monkeypatch.setattr(guard,'confinement',lambda:None)
    monkeypatch.setattr(guard,'memory_full_avg60',lambda:0.0)
    monkeypatch.setattr(X,'guard_services_inactive',lambda run:True)
    current=monitor.active_order()
    observations=iter([current,current,('WO-CHANGED-2',detail)])
    monkeypatch.setattr(monitor,'active_order',lambda:next(observations))
    assert guard.check()==['PRODUCTION_ORDER_CHANGED_DURING_OBSERVATION']
    assert X.immutable_record(root/'monitor/pause-1.json')['reasons']==['PRODUCTION_ORDER_CHANGED_DURING_OBSERVATION']
    monkeypatch.setattr(monitor,'active_order',lambda:current)
    pacer=X.Pacer(guard,clock=lambda:0.0)
    assert not pacer.ready()
