""" GCV-33 (TESTWACHE-203, KOORDINATION>BBS-300, 31.12.): in the remote GUI the BBS status line "new / hold /
refused today" was missing in every BBS window and the side tab - the remote GUI kept the bbs.state of its login
(before the BBS' first count step) for MAX_AGE_S, because snapshot_changed of a local_only snapshot never went to a
network client, also not to the admin the net_admin table opens it to. Fixed by GCV-26 (13fda4e36, DEV-Core); this
test checks exactly the status line over that way: the core's snapshot store builds bbs.state again after the count
step, the new version reaches a network admin (not operator / viewer), and the line it draws has the counts.
Invented calls (MD<n>xxx) only. """
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers the snapshots)
import bbs.bbs_ui_port  # noqa: F401  (bbs.state)
from bbs.bbs_status import BBSStatus
from core.ui_port import events as ev
from core.ui_port.events import UiEvents
from core.ui_port.queries import SNAPSHOTS, Snapshots
from gui.bbs_gui.bbs_status_view import build_lines

ROLES = ('viewer', 'operator', 'admin')


class FakeBBS:
    """ just what BBSStatus.snapshot reads; counts None until the first count step (as after the start) """

    def __init__(self, n_partners=1):
        self._status = BBSStatus()
        self.n = n_partners

    def get_status_snapshot(self):
        return {'bbs_call': 'MD2BBS', 'h_addr': 'MD2BBS.#TEST', 'fwd_on': True, 'queue': 0,
                'partners': [], 'more': 0, 'events': [], **self._status._counts}


def tr(key):
    return {'bbs_st_new': '{} new', 'bbs_st_hold': '{} hold', 'bbs_st_reject': '{} refused today',
            'bbs_st_queue': 'Queue {}'}.get(key, key)


def line_text(snap):
    return ''.join(text for segs, _t in build_lines(snap, tr) for text, _tag in segs)


class TestRemoteStatusLine(unittest.TestCase):
    def setUp(self):
        self.box = FakeBBS()
        self.core = SimpleNamespace(_bbs=self.box, bbs=self.box, get_bbs=lambda: self.box)
        self.events = UiEvents()
        self.store = Snapshots(self.core, self.events)
        self.seen = {}
        self.subs = []
        self.now = 1e6
        for role in ROLES:
            self.seen[role] = []
            self.subs.append(self.events.subscribe(
                lambda kind, f, r=role: self.seen[r].append((f.get('name'), f.get('version'))),
                name=role, kinds={'snapshot_changed'}, client=f'c-{role}', role=role, origin='net'))
        self.addCleanup(self.store.close)

    def refresh(self):
        self.now += 2.0                                         # past refresh_s (1 s): bbs.state is due again
        only = {'bbs.state': SNAPSHOTS['bbs.state']}            # the other snapshots need a real core
        with mock.patch.object(bbs.bbs_ui_port, '_bbs', lambda _core: self.box), \
                mock.patch.dict(SNAPSHOTS, only, clear=True):
            self.store.refresh(now=self.now, budget_s=10.0)
        for sub in self.subs:
            sub.drain()

    def versions(self, role):
        return [v for n, v in self.seen[role] if n == 'bbs.state']

    def test_registered_as_the_window_reads_it(self):
        q = SNAPSHOTS['bbs.state']
        self.assertEqual((q.role, q.local_only), ('admin', True))

    def test_counts_reach_a_network_admin(self):
        self.refresh()                                          # the start: no counts yet
        first = self.store.get('bbs.state')
        self.assertNotIn('new', line_text(dict(first[1])))
        self.box._status.set_counts(new=3, hold=1, reject_today=2)       # the BBS' 60 s count step
        self.refresh()
        version, snap = self.store.get('bbs.state')
        self.assertEqual(version, first[0] + 1)
        self.assertEqual(self.versions('admin')[-1], version)            # the remote admin learns the new version
        text = line_text(dict(snap))
        for part in ('3 new', '1 hold', '2 refused today'):
            self.assertIn(part, text)

    def test_below_admin_learns_nothing(self):
        self.box._status.set_counts(new=1, hold=0, reject_today=0)
        self.refresh()
        self.assertEqual((self.versions('viewer'), self.versions('operator')), ([], []))

    def test_counter_check_old_rule_kept_the_login_version(self):
        """ the rule before GCV-26 (local_only: never to the net): the admin heard nothing - the remote GUI drew the
            login's snapshot without the counts for MAX_AGE_S """
        def old_rule(sub, name):
            q = ev._snapshot_of(name)
            return sub.origin == 'local' or (q is not None and q.local_only is False)
        with mock.patch.object(ev._Sub if hasattr(ev, '_Sub') else type(self.subs[0]), '_may_see_snapshot', old_rule):
            self.box._status.set_counts(new=2, hold=0, reject_today=0)
            self.refresh()
        self.assertEqual(self.versions('admin'), [])

    def test_ten_times_the_partners(self):
        """ x10: the line keeps its counts with many partners (the side tab shows the first ones) """
        self.box.get_status_snapshot = lambda: {
            'bbs_call': 'MD2BBS', 'h_addr': 'MD2BBS', 'fwd_on': True, 'queue': 40, 'more': 0, 'events': [],
            'partners': [{'call': f'MD{n % 9 + 1}B{n:02d}', 'state': 'idle', 'q_pn': 1, 'q_bl': 1} for n in range(40)],
            **self.box._status._counts}
        self.box._status.set_counts(new=10, hold=4, reject_today=0)
        self.refresh()
        text = line_text(dict(self.store.get('bbs.state')[1]))
        self.assertIn('10 new', text)
        self.assertIn('4 hold', text)
        self.assertTrue(self.versions('admin'))


class TestSnapshotPending(unittest.TestCase):
    """ ui_access.snapshot_pending: True only while the remote fetch of that snapshot is out (its done not yet in) """

    def test_pending_window(self):
        import time as _t
        from gui.guiMain import ui_access
        client = SimpleNamespace()
        owner = object()
        with mock.patch.object(ui_access, 'client_of', lambda _o: client):
            self.assertFalse(ui_access.snapshot_pending(owner, 'bbs.state'))
            client._gui_snap_pending = {'bbs.state': _t.monotonic()}
            self.assertTrue(ui_access.snapshot_pending(owner, 'bbs.state'))
            self.assertFalse(ui_access.snapshot_pending(owner, 'aprs.state'))
            client._gui_snap_pending = {'bbs.state': _t.monotonic() - ui_access.SNAP_PENDING_MAX_S - 1}
            self.assertFalse(ui_access.snapshot_pending(owner, 'bbs.state'))     # lost done: asked again anyway
        with mock.patch.object(ui_access, 'client_of', lambda _o: None):
            self.assertFalse(ui_access.snapshot_pending(owner, 'bbs.state'))


class TestCountsAtStart(unittest.TestCase):
    """ GCV-33 rest: the first count step came 30 s after the BBS start (_var_task_60sec + 30) - every overview of
        that half minute (local and remote, also after a BBS restart) had no counts. BBS.__init__ is too heavy for a
        test of its own (DB, ports, tasks): the queue it leaves is read from its code, the step itself runs as the
        60 s task's (test_bbs_status.test_counts_task) """

    def test_init_queues_the_count_step_once(self):
        import ast
        import inspect
        from bbs.bbs_main import BBS
        tree = ast.parse(inspect.getsource(BBS.__init__).lstrip().replace('\n    ', '\n'))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == 'append' and isinstance(n.func.value, ast.Attribute)
                 and n.func.value.attr == '_tasker_q']
        self.assertEqual([c.args[0].value for c in calls], ['_status_counts'])
        self.assertIn('_status_counts', BBS.MIN_STEPS)                       # the 60 s task keeps it current

    def test_the_queued_step_runs_without_tk(self):
        from tests.test_bbs_status import bare_bbs
        box = bare_bbs()
        box._db = mock.Mock()
        box._db.bbs_web_in_count.return_value = 2
        box._db.bbs_count_active.side_effect = lambda exclude_flags=(): 5 if not exclude_flags else 4
        box._tasker_q, box._tasker_q_prio = ['_status_counts'], []
        with mock.patch.object(type(box), '_held_counts_task', lambda _self: None, create=True):
            self.assertTrue(box._tasker_queue())
        self.assertEqual((box._st()._counts['new'], box._st()._counts['hold']), (2, 1))


if __name__ == '__main__':
    unittest.main()
