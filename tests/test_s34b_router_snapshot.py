"""
S3.4b point 1 (PLAN_S3_4B_TAKT_OHNE_WARTEN): routing.health_state, the router icon's state as a snapshot (role
operator, local only) - the alarm frame reads it only when it changed, not as a job each second; before its first
build (or from an older core) the query routing.health. A viewer never reads it (Core order 0, 386fbe794).
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from types import SimpleNamespace
from unittest import mock

import core.routing.routing_ui_port as routing_ui_port
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.queries import QUERIES, SNAPSHOTS, QueryRefused, run_query
from test_ui_port_s2_facade import fake_core, tasker_round


class TestHealthSnapshotRoles(unittest.TestCase):
    """ point 1 in the core: a snapshot that names its role and stays local """

    def test_registered_as_local_operator_snapshot(self):
        self.assertIn('routing.health_state', SNAPSHOTS)
        q = QUERIES['routing.health_state']
        self.assertEqual((q.role, q.local_only), ('operator', True))
        self.assertLessEqual(routing_ui_port.HEALTH_REFRESH_S, 1.0)        # as fast as the old tick

    def test_viewer_sees_only_what_he_may(self):
        core = fake_core()
        core.get_routing_engine = lambda: None
        for client in (LocalClient(core, role='viewer'), NetSession(core, 'viewer')):
            self.addCleanup(client.close)
            with self.subTest(origin=client.origin):
                with self.assertRaises(QueryRefused):
                    run_query(core, client.origin, 'viewer', 'routing.health_state', {}, client=client.client_id)

    def test_not_from_the_net_even_for_admin(self):
        core = fake_core()
        client = NetSession(core, 'operator')       # a network admin: S4 core_only (net_admin)
        self.addCleanup(client.close)
        with self.assertRaises(QueryRefused):
            run_query(core, 'net', 'operator', 'routing.health_state', {}, client=client.client_id)

    def test_same_value_as_the_query(self):
        status = {'links_up': 1, 'links_total': 3, 'problem': 'neighbour_lost'}
        core = SimpleNamespace(get_routing_engine=lambda: SimpleNamespace(
            enabled=True, want_snapshot=lambda *_p: None, latest_snapshot=lambda: {'status': status}))
        self.assertEqual(routing_ui_port._routing_health_state(core), routing_ui_port._routing_health(core))
        self.assertEqual(routing_ui_port._routing_health_state(core)['level'], 'warn')

    def test_built_by_the_core_round_admin_reads_it(self):
        core = fake_core()
        core.get_routing_engine = lambda: None
        client = LocalClient(core, role='admin')
        self.addCleanup(client.close)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        tasker_round(core)
        self.assertEqual(client.query('routing.health_state')['level'], 'off')
        self.assertGreater(client.snapshot_version('routing.health_state'), 0)


class TestRouterIcon(unittest.TestCase):
    """ point 1 in the GUI: the alarm frame reads the snapshot; the job only before its first build """

    def frame(self):
        from gui.guiMain.frames import guiMain_AlarmFrame as af
        return af, SimpleNamespace(_main_gui=object(), _router_health=None)

    def test_reads_the_snapshot_no_job(self):
        af, frame = self.frame()
        state = {'enabled': True, 'level': 'ok', 'links_up': 2, 'links_total': 2, 'problem': None}
        with mock.patch.object(af, 'snapshot', return_value=state) as snap, \
                mock.patch.object(af, 'core_query') as query:
            for _ in range(10):
                self.assertEqual(af.AlarmIconFrame._router_read(frame)['level'], 'ok')
        self.assertEqual({c.args[1] for c in snap.call_args_list}, {'routing.health_state'})
        query.assert_not_called()

    def test_job_only_before_the_first_build(self):
        af, frame = self.frame()
        with mock.patch.object(af, 'snapshot', return_value=None), \
                mock.patch.object(af, 'core_query', return_value={'enabled': True, 'level': 'warn', 'links_up': 0,
                                                                  'links_total': 1, 'problem': 'x'}) as query:
            self.assertEqual(af.AlarmIconFrame._router_read(frame)['level'], 'warn')
        self.assertEqual(query.call_args.args[1], 'routing.health')


if __name__ == '__main__':
    unittest.main()
