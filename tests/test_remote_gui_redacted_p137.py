"""
PRIO 137 (R75, first live test of the remote GUI): a network client gets addresses and secrets redacted ('***',
leaks.redact_result) - the GUI's decoders and models must take that without an exception, and the remote GUI must
not send, each tick, a command its login is not offered (notify.popup_take: core only).

Guard: every facade answer / stream sample below goes through leaks.redact_result (what a viewer or operator gets)
and then through the GUI model or decoder that reads it in the remote GUI - no exception, and the redaction really
hit the sample (else the guard would test nothing).
  1. monitor stream entry   -> core/ui_port/streams.decode_mon            ('axip' masked)
  2. schema.state           -> gui/schema/model.build_view                ('host' masked)
  3. routing status snapshot -> gui/routing/status_model lights           ('ip' masked)
  4. qso stream entry       -> core/ui_port/streams.decode_qso
Plus: the Tk collector takes the event client_state (no warning), the command list of the login
(commands.names_for, NetClient.command_names), and ui_access / core_link / guiNotifyPopup send no command the
login does not offer. Calls MD<n>xxx, addresses RFC 5737. Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import datetime
import logging
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from core.ui_port import areas, commands, leaks, streams
from core.ui_port.dualport import compact_side
from log_assert import assert_no_logs

LOCAL = '127.0.0.1'


def _mon_entry():
    """ a monitor stream entry as streams.feed_monitor builds it (AXIP frame), plain """
    from device_fakes import ui_frame_bytes
    raw = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'mon')
    side = compact_side({'tx': False, 'frame_rawData': raw,
                         'ax25frame': {'rx_time': datetime.datetime(2026, 12, 28, 4, 29, 0), 'modulo': 8}})
    entry = dict(side)
    entry.update(port=1, tx=False, axip=['192.0.2.7', 10093], prp=None)
    return entry


def _schema_state():
    from test_gui_schema_facade_source import _core_state
    return _core_state()


def _routing_snap():
    from test_routing_gui_model import snap
    return snap()


class TestRedactedThroughTheModels(unittest.TestCase):
    """ the guard: what a network client gets (redacted) goes through the GUI's reader without an exception """

    def test_monitor_entry(self):
        entry = _mon_entry()
        self.assertEqual(streams.decode_mon(entry)['axip_add'], ('192.0.2.7', 10093))     # plain: as before
        red = leaks.redact_result(entry)
        self.assertEqual(red['axip'], leaks.REDACTED)
        conf = streams.decode_mon(red)
        self.assertEqual(conf['from_call_str'], 'MD1ABC')
        self.assertEqual(conf.get('axip_add'), ('', 0))     # shown without the address (the frame's default)

    def test_monitor_entry_odd_axip(self):
        entry = _mon_entry()
        for odd in ('***', ['***', '***'], ['192.0.2.7'], ['192.0.2.7', '10093'], ['', 0], [None, 1], 5,
                    ['192.0.2.7', True]):
            with self.subTest(axip=odd):
                entry['axip'] = odd
                self.assertEqual(streams.decode_mon(entry).get('axip_add'), ('', 0))

    def test_schema_state(self):
        from gui.schema import model as m
        state = _schema_state()
        red = leaks.redact_result(state)
        self.assertIsInstance(red.get('host'), str, 'the sample must carry the key host the redact masks')
        view = m.build_view(red)
        self.assertEqual(view.nodes['host'].state, m.NODATA)
        m.build_view(red, prev=m.build_view(red))   # a second tick with prev (rates)

    def test_routing_status(self):
        from gui.routing import status_model as sm
        red = leaks.redact_result(_routing_snap())
        self.assertEqual(red['ip'], leaks.REDACTED)
        for light in (sm.engine_light, sm.bridge_light, sm.ip_light):
            with self.subTest(light=light.__name__):
                light(red)
        sm.circuits_light(red, {})
        self.assertEqual(sm.ip_light(red)[0], sm.OFF)

    def test_qso_entry(self):
        red = leaks.redact_result({'dir': 'RX', 'raw': b'hallo'.hex(), 'time': 1.0})
        self.assertEqual(streams.decode_qso(red), 'hallo')


class TestClientStateEvent(unittest.TestCase):
    def test_tk_collector_takes_client_state(self):
        from gui.guiMain import ui_events_tk
        col = object.__new__(ui_events_tk.TkUiCollector)
        col._unknown = set()
        with assert_no_logs(self, level=logging.WARNING):
            col.handle('client_state', {'state': 'closed', 'why': 'logout', 'since': 1.0, 'remote_system': False})


class TestCommandNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        areas.load()

    def test_core_only_and_local_only_not_listed(self):
        admin = commands.names_for('net', 'admin')
        self.assertNotIn('notify.popup_take', admin)            # core only: refused to every network admin
        self.assertEqual(admin, sorted(admin))
        operator = set(commands.names_for('net', 'operator'))
        self.assertLessEqual(operator, set(admin))
        for name in operator:
            cmd = commands.COMMANDS[name]
            self.assertFalse(cmd.local_only, name)
        local = commands.names_for('local', 'admin')
        self.assertIn('notify.popup_take', local)

    def test_every_listed_command_passes_the_name_checks(self):
        for role in ('viewer', 'operator', 'admin'):
            for name in commands.names_for('net', role):
                cmd = commands.COMMANDS[name]
                with self.subTest(role=role, name=name):
                    self.assertGreaterEqual(commands.role_rank(role), commands.role_rank(cmd.role))

    def test_login_answer_lists_them(self):
        from core.ui_port.net import api
        self.assertEqual(api._command_names('admin'), commands.names_for('net', 'admin'))
        with mock.patch.object(commands, 'names_for', side_effect=RuntimeError('p137')):
            self.assertEqual(api._command_names('admin'), [])


class TestNetClientOfferedNames(unittest.TestCase):
    """ the remote process has only the base tables: an area name in the login's list goes out (no local refusal) """

    def client(self):
        from core.ui_port.net.client import NetClient
        c = NetClient(LOCAL, 10093, tls=False)
        self.addCleanup(c.close)
        return c

    def test_call_async_of_an_offered_area_command(self):
        c = self.client()
        name = 'zzp137.area_cmd'
        self.assertNotIn(name, commands.COMMANDS)
        self.assertEqual(c.call_async(name, {}, lambda *a: None), 0)            # not offered: refused at once
        c.command_names = frozenset({name})
        self.assertGreater(c.call_async(name, {}, lambda *a: None), 0)

    def test_query_async_of_an_offered_area_query(self):
        from core.ui_port import queries
        c = self.client()
        name = 'zzp137.area_query'
        self.assertNotIn(name, queries.QUERIES)
        c._refused[name] = 'QueryRefused: unknown query'           # P176: the core refused it once already
        got = []
        self.assertGreater(c.query_async(name, {}, lambda *a: got.append(a)), 0)
        c.poll()
        self.assertEqual(got, [(False, 'QueryRefused: unknown query', None)])     # its reason, not sent
        c.query_names = frozenset({name})
        self.assertGreater(c.query_async(name, {}, lambda *a: None), 0)


class _Client:
    """ a remote client stand-in: what the GUI sends is recorded """
    origin = 'net'

    def __init__(self, names=None):
        self.command_names = names
        self.sent = []

    def call(self, name, **args):
        self.sent.append(name)
        raise commands.CommandRefused(f"{name}: only at the core's computer")

    def call_async(self, name, args, done, owner=None):
        self.sent.append(name)
        return 0


class TestNoClockDrivenRefusals(unittest.TestCase):
    def test_not_offered_not_sent(self):
        from gui.guiMain import ui_access
        client = _Client(frozenset({'zzp137.other'}))
        self.assertTrue(ui_access.command_refused_before(client, 'notify.popup_take'))
        self.assertEqual(ui_access.command_refused_before(client, 'zzp137.other'), '')
        self.assertEqual(ui_access.command_refused_before(_Client(None), 'notify.popup_take'), '')

    def test_core_only_refusal_kept_for_the_login(self):
        from gui.guiMain import ui_access
        client = _Client(None)
        owner = NS(ui_client=client)
        with mock.patch.object(ui_access, 'client_of', return_value=client):
            for _ in range(5):
                job, why = ui_access._core_call_try(owner, 'notify.popup_take', {})
                self.assertEqual(job, 0)
                self.assertTrue(why)
        self.assertEqual(client.sent, ['notify.popup_take'])         # once, not every tick
        ui_access.forget_login(client)
        self.assertEqual(ui_access.command_refused_before(client, 'notify.popup_take'), '')

    def test_core_link_call_result_not_sent(self):
        from gui.settings import core_link
        client = _Client(frozenset())
        col = NS(result_waiters={}, results_of=lambda c: True, poll_client=None)
        with mock.patch.object(core_link, 'owner_of', return_value=object()), \
                mock.patch.object(core_link.ui_access, 'client_of', return_value=client), \
                mock.patch.object(core_link, '_collector_of', return_value=col):
            for _ in range(3):
                job, why = core_link.call_result(object(), 'notify.popup_take', lambda *a: None)
                self.assertEqual(job, 0)
                self.assertTrue(why)
        self.assertEqual(client.sent, [])

    def test_notify_tasker_quiet_on_a_remote_gui(self):
        from gui import guiNotifyPopup
        master = NS(ui_client=_Client(None))
        with mock.patch.object(guiNotifyPopup, 'remote', return_value=True), \
                mock.patch.object(guiNotifyPopup.core_link, 'call_result') as call:
            for _ in range(3):
                guiNotifyPopup.tasker(master)
        call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
