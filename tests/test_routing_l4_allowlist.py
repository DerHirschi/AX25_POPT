"""
Allow list per port for NET/ROM L4 circuits (DEV-Security, security API call_allowed, kind 'l4'):
an incoming CONREQ is checked against the allow list of the port its L3 neighbour is on, after the
block list. '' accepts; 'reject' and 'ignore' both give a choked CONACK (no session, no downlink).
A failing check refuses (B-0318). Without a port (old callers) there is no allow list check.
Calls are free inventions (MD<n>xxx).
"""
import logging
import types
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import core.security as security_mod
from ax25.ax25_netrom import codec
from ax25.ax25_netrom.l4 import NetRomL4, DISCONNECTED
from cfg.popt_config import POPT_CFG
from core.routing import engine as engine_mod
from core.routing.engine import RoutingEngine
import UserDB.UserDBmain as userdb_main
from tests.log_assert import assert_no_logs

NODE = 'MD1NOD'


class StubSecurity:
    def __init__(self, verdict=''):
        self.verdict = verdict
        self.calls = []

    def call_allowed(self, port_id, call, kind='sabm', station=''):
        self.calls.append((port_id, call, kind, station))
        if isinstance(self.verdict, Exception):
            raise self.verdict
        return self.verdict.get(call, '') if isinstance(self.verdict, dict) else self.verdict


class TestL4AllowList(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(type(POPT_CFG), 'global_rights', new_callable=mock.PropertyMock,
                              return_value=dict(block_list=['MD6BAD'])),
            mock.patch.object(userdb_main, 'USER_DB', SimpleNamespace(get_entry=lambda call, add_new=True: None)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.sec = StubSecurity()
        p = mock.patch.object(security_mod, '_instance', self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.sent, self.events, self.stats = [], [], []
        eng = SimpleNamespace(
            enabled=True, node_call=NODE, params=dict(t_window=4, timeout=600),
            l3=SimpleNamespace(send_l4=lambda node, data, port_ok=None: self.sent.append(bytes(data)) or True),
            stat=self.stats.append, is_local_station=lambda call: call == NODE,
            downlink_route=lambda call: dict(call=call) if call == 'MD5LOC' else None,
            l4_event=lambda cir, kind, session=None: self.events.append(kind),
            db=SimpleNamespace(log_change=lambda *a: None), _l4_refused={})
        eng.accept_l4 = types.MethodType(RoutingEngine.accept_l4, eng)
        self.eng = eng
        self.l4 = NetRomL4(eng)
        self.peer = SimpleNamespace(call='MD3NBR', port_id=2)

    def conreq(self, user, dest=NODE, idx=3, cid=7, peer='default'):
        data = bytearray(codec.l4_header(idx, cid, 0, 0, codec.OP_CONNECT_REQUEST))
        data.append(4)
        data += codec.encode_ax25call(user)
        data += codec.encode_ax25call('MD3ORG')
        payload = bytes(15) + bytes(data)       # L3 header (not read by l4.rx_frame) + transport
        self.l4.rx_frame(self.peer if peer == 'default' else peer, 'MD3ORG', dest, payload)

    def refused(self) -> bool:
        return bool(self.sent) and self.sent[-1][4] == codec.encode_opcode(codec.OP_CONNECT_ACK, choke=True)

    def test_allowed_gets_a_session_and_the_neighbours_port_is_checked(self):
        self.conreq('MD9USR')
        self.assertEqual(self.events, ['incoming'])
        self.assertFalse(self.refused())
        self.assertEqual(self.sec.calls, [(2, 'MD9USR', 'l4', NODE)])

    def test_reject_and_ignore_both_give_a_choked_conack(self):
        for n, verdict in enumerate(('reject', 'ignore')):
            self.sec.verdict = verdict
            self.sent.clear()
            self.conreq('MD9USR', idx=n + 1)
            self.assertTrue(self.refused(), verdict)
        self.assertEqual(self.events, [])
        self.assertTrue(all(c.state == DISCONNECTED and c.session is None for c in self.l4.circuits))
        self.assertEqual(self.stats.count('l4_not_allowed'), 2)

    def test_no_own_log_line(self):
        """call_allowed writes the logbook line and the event itself"""
        self.sec.verdict = 'reject'
        with assert_no_logs(self, engine_mod.logger, logging.DEBUG):
            self.conreq('MD9USR')
        self.assertTrue(self.refused())

    def test_downlink_station_is_the_destination(self):
        self.sec.verdict = {'MD8OUT': 'reject'}
        self.conreq('MD8OUT', dest='MD5LOC')
        self.assertTrue(self.refused())
        self.assertEqual(self.sec.calls[-1], (2, 'MD8OUT', 'l4', 'MD5LOC'))
        self.conreq('MD9USR', dest='MD5LOC', idx=4)
        self.assertEqual(self.events, ['downlink'])

    def test_block_list_first(self):
        self.conreq('MD6BAD')
        self.assertTrue(self.refused())
        self.assertEqual(self.sec.calls, [])

    def test_failing_check_refuses(self):
        self.sec.verdict = RuntimeError('allow list broken')
        with self.assertLogs(engine_mod.logger, logging.ERROR):
            self.conreq('MD9USR')
        self.assertTrue(self.refused())
        self.assertEqual(self.events, [])

    def test_without_port_no_check(self):
        self.sec.verdict = 'reject'
        self.assertTrue(self.eng.accept_l4(NODE, 'MD9USR'))
        self.conreq('MD9USR', peer=SimpleNamespace(call='MD3NBR'))     # neighbour without port_id
        self.assertFalse(self.refused())
        self.assertEqual(self.sec.calls, [])

    def test_null_security_accepts(self):
        with mock.patch.object(security_mod, '_instance', security_mod.NullSecurity()):
            self.conreq('MD9USR')
        self.assertEqual(self.events, ['incoming'])


if __name__ == '__main__':
    unittest.main()
