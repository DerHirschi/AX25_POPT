"""
Security hunt R53 (DEV-Security, DEV-Security/jagd_r53, taken over by DEV-Core after the fixes): attacks on the S2 facade (dispatch / run_query / wire / events) from a network session.
Free inventions only (MD<n>xxx, RFC 5737). Fake core, no Tk.
"""
import json
import time
import unittest

from core.ui_port import commands, wire
from core.ui_port.client import NetSession
from core.ui_port.commands import COMMANDS, CommandRefused, dispatch
from core.ui_port.queries import QueryRefused
from tests.test_ui_port_s2_facade import Conn, fake_core


class Base(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)


class TestRoleAndOrigin(Base):
    def test_role_escalation_by_argument(self):
        net = NetSession(self.core, 'viewer')
        for role in ('admin', 'operator'):
            with self.assertRaises(CommandRefused):
                dispatch(self.core, 'net', role, 'chan.set_rnr', {'ch_id': 3, 'on': True}, client=net.client_id)
        with self.assertRaises(CommandRefused):
            dispatch(self.core, 'local', 'viewer', 'chan.set_rnr', {'ch_id': 3, 'on': True}, client=net.client_id)

    def test_closed_session_id_dead(self):
        net = NetSession(self.core, 'operator')
        cid = net.client_id
        net.close()
        with self.assertRaises(CommandRefused):
            dispatch(self.core, 'net', 'operator', 'chan.set_rnr', {'ch_id': 3, 'on': True}, client=cid)

    def test_cfg_and_local_only_from_net_admin(self):
        """ local_only from the net: shut for an operator; a network admin: core/ui_port/net_admin.py (S4 core_only,
        tests/test_ui_port_net_admin_r69.py). cfg.get: since CORE-158 (WEB>CORE-20) open to a network admin, but
        only redacted (secret_result 'redact', tests/test_cfg_patch_web_core158.py); below admin still refused """
        net = NetSession(self.core, 'operator')
        for name in [n for n, c in COMMANDS.items() if c.local_only]:
            with self.subTest(name), self.assertRaises(CommandRefused):
                net.call(name)
        with self.assertRaises(QueryRefused):
            NetSession(self.core, 'operator').query('cfg.get', area='port_cfgs')
        from core.ui_port.queries import QUERIES, SECRET_REDACT
        self.assertEqual(QUERIES['cfg.get'].secret_result, SECRET_REDACT)

    def test_name_tricks(self):
        net = NetSession(self.core, 'admin')
        for name in ('CFG.save', ' cfg.save', 'cfg.save ', 'cfg..save', 'cfg.save\x00', '__class__', ''):
            with self.subTest(name), self.assertRaises(CommandRefused):
                net.call(name)

    def test_non_str_client_id(self):
        NetSession(self.core, 'admin')
        for bad in (None, 1, ['net1'], b'net1'):
            with self.subTest(bad), self.assertRaises(CommandRefused):
                dispatch(self.core, 'net', 'admin', 'chan.set_rnr', {'ch_id': 3, 'on': True}, client=bad)


class TestArgs(Base):
    def test_type_confusion(self):
        net = NetSession(self.core, 'operator')
        for args in ({'ch_id': '3', 'on': True}, {'ch_id': 3.0, 'on': True}, {'ch_id': True, 'on': True},
                     {'ch_id': 3, 'on': 1}, {'ch_id': 3, 'on': True, 'x': 1}, {'ch_id': [3], 'on': True},
                     {'ch_id': float('nan'), 'on': True}):
            with self.subTest(args), self.assertRaises(CommandRefused):
                dispatch(self.core, 'net', 'operator', 'chan.set_rnr', args, client=net.client_id)

    def test_kwargs_injection(self):
        """ an argument named like a parameter of fnc(core, ...) must not reach the function """
        net = NetSession(self.core, 'operator')
        with self.assertRaises(CommandRefused):
            dispatch(self.core, 'net', 'operator', 'chan.set_rnr', {'core': 1, 'ch_id': 3, 'on': True},
                     client=net.client_id)


class TestWire(unittest.TestCase):
    """ what the S3 transport gets from the network goes through wire.loads first """
    def _refused(self, text):
        try:
            wire.loads(text)
        except (ValueError, TypeError, RecursionError):
            return True
        return False

    def test_deep_nesting(self):
        self.assertTrue(self._refused('[' * 100000 + ']' * 100000))

    def test_int_keys_garbage(self):
        for text in ('{"__int_keys__": 5}', '{"__int_keys__": [[[1], 2]]}', '{"__int_keys__": [[1]]}'):
            with self.subTest(text):
                self.assertTrue(self._refused(text))

    def test_nan_rejected(self):
        """ SOLL: NaN/Infinity are not JSON; loads should refuse them (dumps does) """
        try:
            v = wire.loads('{"a": NaN, "b": Infinity}')
        except ValueError:
            return
        self.fail(f'loads accepted {v!r}')


class TestEventsToNet(Base):
    def test_event_fields_are_plain_for_net(self):
        """ SOLL: a net subscription must get copies of plain data (publish hands fields over as they are) """
        net = NetSession(self.core, 'viewer')
        got = []
        net.subscribe(lambda k, f: got.append((k, f)), kinds={'aprs_monitor'})
        live = {'rx_time': object()}
        self.core.ui_events.publish('aprs_monitor', pack=live)
        self.core.ui_events.drain_owned() if hasattr(self.core.ui_events, 'drain_owned') else None
        for sub in list(getattr(self.core.ui_events, '_subs', [])):
            if hasattr(sub, 'drain'):
                sub.drain()
        for kind, fields in got:
            with self.subTest(kind):
                wire.dumps(fields)          # TypeError: a live object reached the net side


class TestCommandRate(Base):
    def test_net_commands_rate_limited(self):
        """ SOLL: commands from 'net' cost rate like queries (audit log flood otherwise) """
        net = NetSession(self.core, 'operator')
        accepted = 0
        t0 = time.monotonic()
        for i in range(500):
            try:
                net.call('chan.bell_ack', ch_id=3)
                accepted += 1
            except CommandRefused:
                pass
            self.core.ui_jobs.run_fast()
        self.assertLess(accepted, 100, f'{accepted} commands in {time.monotonic() - t0:.2f} s')


if __name__ == '__main__':
    unittest.main()
