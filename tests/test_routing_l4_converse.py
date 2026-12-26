"""CONV at the node prompt of a NET/ROM L4 session (proposal DEV-Converse, CONVERSE>NETROM-5):
users over L4 get into the converse like over AX.25; a configured converse partner (TNN conversd
with its ConvSSID) becomes a host link. Invented calls only."""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_netrom import l4_session as l4mod
from ax25.ax25_netrom.l4_session import NetRomL4Session
from cli.LocalConverse import LocalConverse
from cli.cli_frontends.cliConv import ConverseCLI
from cli.cli_frontends.cliConvLink import ConverseLinkCLI
from tests.test_converse_links import cfg, link_cfg


class _Engine:
    def __init__(self):
        self.sent = []

    def l4_send(self, cir, data):
        self.sent.append(bytes(data))
        return True

    def l4_disconnect(self, cir):
        return None


def _user(_call, add_new=True):
    return SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=1, cli_sidestop=0, sys_pw='',
                           sys_pw_parm=[], TYP='', Name='x', bbs_newUser=False, LOC='', last_conn=None,
                           sys_pw_autologin=False)


def setup(get_entry=_user):
    eng = _Engine()
    popt = mock.MagicMock()
    popt.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None,
                                              end_connection=lambda conn: None,
                                              update_conn_history=lambda *a, **k: None)
    popt.userDB = SimpleNamespace(get_entry=get_entry)
    popt.get_routing_engine = lambda: SimpleNamespace(node_call='MD1NOD', l4_send=eng.l4_send,
                                                      l4_disconnect=eng.l4_disconnect)
    popt.get_gui = lambda: None
    popt.get_bbs = lambda: None
    conv = cfg(host_links=[link_cfg('md2nod', 'MD2NOD', mode='accept', port_id=-1)])
    with mock.patch('cfg.popt_config.POPT_CFG.get_converse_cfg', return_value=conv):
        lc = LocalConverse(popt)
    popt.get_loConverse.return_value = lc
    return eng, popt, lc


def session(popt, call, real_cli=False):
    patches = [mock.patch.object(NetRomL4Session, '_init_prp', lambda s: l4mod._DummyPRP())]
    if not real_cli:
        patches.append(mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock(call_unproven=lambda: False))))
    for p in patches:
        p.start()
    try:
        s = NetRomL4Session(popt, call, 'MD1NOD', port_id=0, incoming=True,
                            # origin_node: the caller's node; a partner is a host link only from
                            # its own node (review R21, DEV-Converse)
                            circuit=SimpleNamespace(state=2, tx_in=deque(), numtx=0,
                                                    origin_node=call.split('-')[0]))
    finally:
        for p in patches:
            p.stop()
    return s


class TestL4SessionConverse(unittest.TestCase):
    def test_users_talk_over_l4(self):
        eng, popt, lc = setup()
        a, b = session(popt, 'MD7ABC'), session(popt, 'MD8XYZ')
        self.assertTrue(a.enter_converse_cli())
        self.assertTrue(b.enter_converse_cli())
        self.assertIsInstance(a.cli, ConverseCLI)
        self.assertIn(b'md7abc', lc.online_text().lower())
        eng.sent.clear()
        a.receive_netrom_data(b'Hallo zusammen\r')
        a.cron()
        b.cron()
        self.assertIn(b'Hallo zusammen', b''.join(eng.sent))
        a.on_netrom_disconnect('disc')
        self.assertNotIn(b'md7abc', lc.online_text().lower())
        self.assertIn(b'md8xyz', lc.online_text().lower())

    def test_tnn_partner_becomes_host_link(self):
        eng, popt, lc = setup()
        s = session(popt, 'MD2NOD-3')                      # TNN dials with its ConvSSID
        self.assertTrue(s.enter_converse_cli())
        self.assertIsInstance(s.cli, ConverseLinkCLI)
        s.receive_netrom_data(b'/\xff\x80HOST md2nod PP-3.14t Admpun\r'
                              b'/\xff\x80USER md9tnn md2nod 1800000000 -1 0 Hi\r')
        s.cron()
        lc.tick()
        self.assertEqual([r['state'] for r in lc.link_rows()], ['up'])
        self.assertIn(b'md9tnn', lc.online_text().lower())
        s.on_netrom_disconnect('disc')
        lc.tick()
        self.assertNotEqual([r['state'] for r in lc.link_rows()], ['up'])
        self.assertNotIn(b'md9tnn', lc.online_text().lower())


class TestUnknownCaller(unittest.TestCase):
    def test_cli_output_without_user_db_entry(self):
        """An L4 caller without a user DB entry (_DummyUser): the station CLI can write."""
        eng, popt, _lc = setup(get_entry=lambda call, add_new=True: None)
        s = session(popt, 'MD6NEW', real_cli=True)
        self.assertIsInstance(s.user_db_ent, l4mod._DummyUser)
        s.cli.send_output(b'line 1\rline 2\r')
        s.cron()
        self.assertIn(b'line 2', b''.join(eng.sent))


if __name__ == '__main__':
    unittest.main()
