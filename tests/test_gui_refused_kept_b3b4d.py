import cli  # noqa: F401  (import order: avoids circular imports)
""" Audit 122 B3/B4/D (KOORDINATION>GUI-261): portgroup.state (port group window, each TICK) and station.snapshot
(station monitor, each tick) went over the window's own client - local only, so a remote GUI got a refusal in every
tick (a round trip and an audit line each). D: a query refused for the role or for step-up was asked again on every
call. Now ui_access keeps such a refusal per client and login (local only, the role: until the login changes;
step-up: until a step-up is accepted); a timeout or a limit is not kept. Stub client of 100 ms per query. Tk-free. """
import time
import unittest
from types import SimpleNamespace

from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QueryRefused, QueryTimeout
from gui.guiMain import ui_access as ua

STUB_S = 0.100
LOCAL = 'portgroup.state: only from the local user interface'


class Client:
    def __init__(self, error=None, value=None):
        self.asked, self.error, self.value = [], error, value

    def query(self, name, **args):
        self.asked.append((name, args))
        time.sleep(STUB_S)
        if self.error is not None:
            raise self.error
        return self.value


class TestClientQueryWhy(unittest.TestCase):
    def test_local_only_asked_once_per_login(self):
        client = Client(QueryRefused(LOCAL))
        t = time.perf_counter()
        for _ in range(10):
            value, why = ua.client_query_why(client, 'portgroup.state', port_id=1)
            self.assertIsNone(value)
            self.assertTrue(why)
        self.assertEqual(len(client.asked), 1, 'refused as local only: not asked again')
        self.assertLess(time.perf_counter() - t, 3 * STUB_S)
        ua.forget_login(client)
        ua.client_query_why(client, 'portgroup.state', port_id=1)
        self.assertEqual(len(client.asked), 2, 'a new login asks again')

    def test_role_kept_step_up_until_accepted(self):
        role = Client(QueryRefused("station.snapshot: needs role 'operator'"))
        for _ in range(3):
            ua.client_query_why(role, 'station.snapshot', call='MD2ABC')
        self.assertEqual(len(role.asked), 1)
        ua.forget_step_up_refusals(role)
        ua.client_query_why(role, 'station.snapshot', call='MD2ABC')
        self.assertEqual(len(role.asked), 1, 'a role refusal stays after a step-up')
        step = Client(CommandRefused('StepUpRequired: security.list: enter the password again'))
        for _ in range(3):
            ua.client_query_why(step, 'security.list')
        self.assertEqual(len(step.asked), 1)
        ua.forget_step_up_refusals(step)
        ua.client_query_why(step, 'security.list')
        self.assertEqual(len(step.asked), 2, 'after the step-up asked again')

    def test_counter_check_other_errors_not_kept(self):
        client = Client(QueryRefused('portgroup.state: rate limit'))
        for _ in range(3):
            ua.client_query_why(client, 'portgroup.state')
        self.assertEqual(len(client.asked), 3, 'a limit is no lasting refusal')
        client = Client(QueryTimeout('query timed out'))
        with self.assertRaises(QueryTimeout):
            ua.client_query_why(client, 'portgroup.state')
        ok = Client(value={'snapshot': {}})
        self.assertEqual(ua.client_query_why(ok, 'portgroup.state'), ({'snapshot': {}}, ''))
        self.assertEqual(ua.client_query_why(None, 'portgroup.state'), (None, ua.NO_CONNECTION))


class TestCoreQueryWhyRole(unittest.TestCase):
    def test_role_refusal_not_asked_again(self):
        client = Client(QueryRefused("userdb.locations: needs role 'operator'"))
        owner = SimpleNamespace()
        orig = ua.client_of
        ua.client_of = lambda _o: client
        self.addCleanup(setattr, ua, 'client_of', orig)
        for _ in range(4):
            value, why = ua.core_query_why(owner, 'userdb.locations')
            self.assertIsNone(value)
            self.assertIn('needs role', why)
        self.assertEqual(len(client.asked), 1)


class TestWindows(unittest.TestCase):
    def test_station_monitor_poller(self):
        from gui.station_monitor.window import FacadePoller
        client = Client(QueryRefused('station.snapshot: only from the local user interface'))
        poller = FacadePoller(client, 'MD2ABC')
        t = time.perf_counter()
        for _ in range(10):
            self.assertFalse(poller.poll())
        self.assertEqual(len(client.asked), 1)
        self.assertLess(time.perf_counter() - t, 3 * STUB_S)
        ok = FacadePoller(Client(value={'call': 'MD2ABC'}), 'MD2ABC')
        self.assertTrue(ok.poll())
        self.assertEqual(ok.latest, {'call': 'MD2ABC'})

    def test_port_group_live_group(self):
        from gui.portgroup import window as pw
        client = Client(QueryRefused(LOCAL))
        win = pw.PortGroupWin.__new__(pw.PortGroupWin)
        win._ui, win._state_failed, win.gid = client, False, 0
        win.form = SimpleNamespace(saved_primary=lambda gid: 1)
        with self.assertLogs('PoPT', level='WARNING'):
            for _ in range(5):
                self.assertIsNone(win.live_group())
        self.assertEqual(len(client.asked), 1)
        win._ui = Client(value={'snapshot': {'primary': 1}, 'stations': []})
        self.assertEqual(win.live_group().port_id, 1)


if __name__ == '__main__':
    unittest.main()
