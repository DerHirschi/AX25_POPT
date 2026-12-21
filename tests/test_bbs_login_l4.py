"""Review R18 M3b: the auto login never answers on an INCOMING NET/ROM L4 session (MD5 oracle).
Built like core.routing.engine._new_incoming_session: the direction is a constructor argument
(incoming=, set before the CLI is built, cf9f1bab).
Invented calls and passwords only."""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom import l4_session as l4mod
from ax25.ax25_netrom.l4_session import NetRomL4Session
from cli.cli_main import login_pw as lp

PW = 'Qz7 kw3Lp9xA'
CHALLENGE = '1234567890'


class _Engine:
    def __init__(self):
        self.sent = []

    def l4_send(self, cir, data):
        self.sent.append(bytes(data))
        return True

    def l4_disconnect(self, cir):
        pass


def _entry(pw_type):
    return SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=0, cli_sidestop=0,
                           sys_pw=PW, sys_pw_parm=[1, 0, 'SYS'], sys_pw_autologin=True, sys_pw_type=pw_type,
                           TYP='', Name='x', bbs_newUser=False, last_conn=None, Distance=0)


class TestL4IncomingAutoLogin(unittest.TestCase):
    def session(self, pw_type, incoming):
        eng = _Engine()
        ent = _entry(pw_type)
        popt = mock.MagicMock()
        popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                                  end_connection=lambda conn: None)
        popt.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: ent)
        popt.get_routing_engine = lambda: eng
        popt.get_gui = lambda: None
        popt.get_bbs = lambda: None
        stat = {'stat_parm_Call': 'MD1NOD', 'stat_parm_cli': 'USER'}
        with mock.patch.object(NetRomL4Session, '_init_prp',
                               lambda s: l4mod._DummyPRP()), \
                mock.patch.object(l4mod.POPT_CFG, 'get_stat_CFG_fm_call', return_value=stat):
            # like engine._new_incoming_session: the direction is a constructor argument (set before
            # the CLI is built, cf9f1bab); an outgoing session knows the node it asked for (requested_call)
            s = NetRomL4Session(popt, dest_call='MD2EVL', own_call='MD1NOD', port_id=0,
                                circuit=SimpleNamespace(state=2, tx_in=deque(), numtx=0), incoming=incoming)
        if incoming:
            s.start_cli()
        return eng, s

    def sent_text(self, eng, s):
        out = b''.join(eng.sent)
        try:
            out += bytes(s.tx_buf_rawData.get_all()) if hasattr(s.tx_buf_rawData, 'get_all') else b''
        except Exception:
            pass
        return out

    def feed(self, s, text):
        s.cli.cli_exec(text.encode())

    def test_incoming_never_answers(self):
        for pw_type, prompt in (('MD5', f'MD2EVL> [{CHALLENGE}]\r'), ('BAYCOM', 'MD2EVL> 1 2 3 4 5\r')):
            with self.subTest(pw_type=pw_type):
                eng, s = self.session(pw_type, incoming=True)
                captured = []
                s.cli.send_output = lambda out, env_vars=True: captured.append(str(out))
                self.feed(s, prompt)
                self.feed(s, prompt)
                text = ''.join(captured)
                self.assertNotIn(lp.md5_response(CHALLENGE, PW), text)
                self.assertNotIn(lp.baycom_expected(PW, [1, 2, 3, 4, 5]) + '\r', text)
                self.assertIsNone(s.cli._sys_login)
                self.assertNotEqual(s.cli.state_index, 6)

    def test_outgoing_still_answers(self):
        eng, s = self.session('MD5', incoming=False)
        captured = []
        s.cli.send_output = lambda out, env_vars=True: captured.append(str(out))
        self.assertEqual(s.cli.state_index, 6)
        self.feed(s, f'MD2EVL> [{CHALLENGE}]\r')
        self.assertIn(lp.md5_response(CHALLENGE, PW), ''.join(captured))


if __name__ == '__main__':
    unittest.main()
