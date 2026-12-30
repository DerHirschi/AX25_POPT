import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from core.security import cli_view, install, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine

IP_A = '203.0.113.7'
IP_P = '198.51.100.9'          # protected in these tests


def make_node_cli(sysop=True):
    from cli.cli_frontends.cliNODE import NodeCLI
    conn = MagicMock()
    conn.get_stat_cfg = {'stat_parm_Call': 'XXNONE'}
    conn.my_call_str, conn.to_call_str, conn.port_id = 'TEST01', 'MD8TES', 0
    conn.own_port.popt_handler.get_routing_engine.return_value = None
    with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
        node = NodeCLI(conn)
    node._BaycomAuth_srv._is_auth = sysop
    node._encoding = ('UTF-8', 'ignore')
    node.rights_manager = MagicMock()
    node.rights_manager.is_cli_right.return_value = False
    # E12.08: MD8TES is an admin (SYS makes him the sysop); a function right counts as named in his rights
    node.rights_manager.sys_login_sysop.return_value = True
    node.rights_manager.cli_right_named.side_effect = lambda *a, **k: node.rights_manager.is_cli_right(*a, **k)
    return node


class SecCliEnv(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_cli_')
        self.cfg = {0: {}, 1: {}}
        self.eng = SecurityEngine(getNew_security_cfg(), self.dir, call_cfg_get=lambda: self.cfg,
                                  call_cfg_set=self.set_block, port_ids=lambda: [0, 1])
        self.eng.protect.replace([IP_P])
        self.eng._running = True
        install(SecurityAPI(self.eng, SecurityAdmin(self.eng)))
        typ = patch('core.security.port_allow.port_type', return_value='KISSTCP')     # configured radio ports
        typ.start()
        self.addCleanup(typ.stop)

    def set_block(self, cfg):
        self.cfg = cfg

    def tearDown(self):
        uninstall()
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_sec(self, node, args=''):
        self.eng.publish_snapshot()
        node.set_parameter([a.encode() for a in args.split()] if args else [])
        return node._command_set['SEC'][1]()


class TestSecCli(SecCliEnv):
    def test_needs_sysop(self):
        node = make_node_cli(sysop=False)
        self.assertIn('Sysop login', self.run_sec(node))
        node.rights_manager.is_cli_right.return_value = True          # right 'security_sysop'
        node.rights_manager.sys_login_sysop.return_value = False      # a basic user with the right
        self.assertIn('Sysop login', self.run_sec(node))              # E12.09: the right needs SYS too
        node._BaycomAuth_srv._is_auth = True
        self.assertIn('PoPT Security', self.run_sec(node))

    def test_telnet_guest_claiming_a_call_gets_no_sec(self):
        # RECHTE>SECURITY-2: the claimed call has 'security_sysop' without login - a guest must not get it
        node = make_node_cli(sysop=False)
        node.rights_manager.is_cli_right.return_value = True
        node._connection.fixed_rights_level = 'telnet_guest'
        self.assertIn('Sysop login', self.run_sec(node))
        # level-true fake: a fixed level (telnet guest) is never the sysop (rights_manager.sys_login_sysop)
        node.rights_manager.sys_login_sysop.side_effect = lambda call, level='': not level
        node._BaycomAuth_srv._is_auth = True                            # E12.08: SYS does not lift the guest
        self.assertIn('Sysop login', self.run_sec(node))

    def test_overview_frame_ascii_and_width(self):
        self.eng.register_service('axip', proto='udp', port_id=1, local=('0.0.0.0', 10093))
        self.eng.count('axip', IP_A, rx=1234, port_id=1)
        self.eng.ban(IP_A, 600, reason='test garbage')
        out = self.run_sec(make_node_cli())
        lines = out.strip('\r').split('\r')
        self.assertTrue(all(len(ln) <= cli_view.WIDTH for ln in lines), max(len(ln) for ln in lines))
        self.assertTrue(all(ord(ch) < 128 for ch in out))
        self.assertTrue(lines[0].startswith('+-[ PoPT Security ]'))
        self.assertIn('axip', out)
        self.assertIn('1.2k', out)
        self.assertIn(IP_A, out)

    def test_l25_waits_and_unlock(self):
        node = make_node_cli()
        self.assertIn('No login waits', self.run_sec(node, 'WAITS'))
        for _ in range(6):
            self.eng.report('prp', '', 'login_fail', call=f'MD2PRP-{_}')
        out = self.run_sec(node, 'W')
        self.assertIn('MD2PRP', out)
        self.assertIn('prp', out)
        self.assertIn('lifted (prp)', self.run_sec(node, 'UNLOCK md2prp-7'))       # any SSID
        self.assertEqual(self.eng.login_wait('prp', 'MD2PRP'), 0)
        self.assertIn('has no login wait', self.run_sec(node, 'UNLOCK MD2PRP'))
        self.assertEqual(self.eng._audit[-1]['detail']['source'], 'CLI MD8TES')

    def test_o1_owncall_view(self):
        node = make_node_cli()
        self.assertIn('measuring and notices are off', self.run_sec(node, 'OWNCALL'))
        self.eng.own_calls.register('t', lambda: ['MD2SAW-7'])
        self.eng.own_calls.apply_cfg({'measure': True, 'startup_grace_s': 0})
        f = MagicMock(via_calls=[], data_bytes=b"", axip_add=('203.0.113.9', 10093))
        f.from_call.call, f.from_call.ssid, f.from_call.call_str = 'MD2SAW', 7, 'MD2SAW-7'
        f.to_call.call_str, f.ctl_byte.flag = 'CQ', 'UI'
        self.eng.own_calls.rx(f, 5, 'AXIP')
        self.eng.publish_snapshot()
        out = self.run_sec(node, 'OWNCALL')
        self.assertIn('MD2SAW-7', out)
        self.assertNotIn('203.0.113.9', out)
        self.assertTrue(all(len(line) <= 80 for line in out.split('\r')))

    def test_o2_owncall_known_and_del(self):
        node = make_node_cli()
        self.eng.own_calls.register('t', lambda: ['MD2SAW-7'])
        self.eng.own_calls.apply_cfg({'warn': True, 'startup_grace_s': 0})
        f = MagicMock(via_calls=[], data_bytes=b"", axip_add=('', 0))
        f.from_call.call, f.from_call.ssid, f.from_call.call_str = 'MD2SAW', 7, 'MD2SAW-7'
        f.to_call.call_str, f.ctl_byte.flag = 'CQ', 'UI'
        self.eng.own_calls.rx(f, 5, 'KISSTCP')
        self.eng.own_calls.rx(f, 5, 'KISSTCP')
        self.eng.tick()
        out = self.run_sec(node, 'OWNCALL')
        self.assertIn('Notices on  given 1', out)
        self.assertIn('SEC OWNCALL KNOWN', out)
        self.assertEqual([n['area'] for n in self.eng.notices.list(states=('open',))], ['own_call'])
        out = self.run_sec(node, 'OWNCALL KNOWN md2saw-7 p5|direct')
        self.assertIn('Known devices (1)', out)
        self.assertEqual(self.eng.notices.list(states=('open',)), [])
        self.assertEqual(self.eng._audit[-1]['action'], 'sec_own_call_known')
        self.assertIn('Error', self.run_sec(node, 'OWNCALL KNOWN MD2SAW-99'))
        self.assertIn('is not a known device', self.run_sec(node, 'OWNCALL DEL MD2SAW-7'))
        self.assertNotIn('Known devices', self.run_sec(node, 'OWNCALL DEL MD2SAW-7 p5|direct'))
        self.assertIn('KNOWN|DEL', self.run_sec(node, 'OWNCALL FOO'))
        self.assertTrue(all(len(line) <= 80 and line.isascii() for line in out.split('\r')))

    def test_c2_notices_and_ack(self):
        node = make_node_cli()
        self.assertIn('No open notices', self.run_sec(node, 'NOTICES'))
        nid = self.eng.notice('bbs', 'login_fail', text='Fehllogins MD1ABC', ref='call:MD1ABC')
        out = self.run_sec(node, 'N')
        self.assertIn('Fehllogins MD1ABC', out)
        self.assertTrue(all(ord(ch) < 128 for ch in out))
        self.assertIn('1 notice(s) marked', self.run_sec(node, f'ACK {nid}'))
        self.assertEqual(self.eng.notices.get(nid)['state'], 'seen')
        self.assertIn('No open notice', self.run_sec(node, 'ACK ALL'))
        self.assertEqual(self.eng._audit[-1]['action'], 'notice_seen')

    def test_ban_unban_and_force(self):
        node = make_node_cli()
        out = self.run_sec(node, f'BAN {IP_A} 30 bot scanning')
        self.assertIn('bot scanning', out)
        ban = self.eng.bans.get(IP_A)
        self.assertAlmostEqual(ban['until'] - ban['start'], 1800, delta=2)
        self.assertEqual(ban['note'], 'CLI MD8TES')
        self.assertIn('protected', self.run_sec(node, f'BAN {IP_P}'))
        self.assertIn('SEC BAN!', self.run_sec(node, f'BAN {IP_P}'))
        self.assertFalse(self.eng.bans.is_banned(IP_P))
        self.run_sec(node, f'BAN! {IP_P} P')
        self.assertEqual(self.eng.bans.get(IP_P)['until'], 0)
        self.assertIn('unbanned', self.run_sec(node, f'UNBAN {IP_A}'))
        self.assertIn('not banned', self.run_sec(node, f'UNBAN {IP_A}'))
        self.assertIn('Error', self.run_sec(node, 'BAN nonsense'))

    def test_s11_zero_minutes_and_unicode_digits(self):
        node = make_node_cli()
        self.assertIn('1 or more', self.run_sec(node, f'BAN {IP_A} 0'))
        self.assertFalse(self.eng.bans.is_banned(IP_A))               # "0" was permanent before
        out = self.run_sec(node, f'BAN {IP_A} \u00b2 superscript')     # isdigit() -> int() raised
        self.assertTrue(self.eng.bans.is_banned(IP_A), out)
        self.assertNotEqual(self.eng.bans.get(IP_A)['until'], 0)
        self.run_sec(node, 'EV \u00b2')
        self.run_sec(node, 'CALL N0CALL R \u00b2')

    def test_s3_error_in_command_does_not_raise(self):
        node = make_node_cli()

        def broken(*args, **kwargs):
            raise RuntimeError('deque mutated during iteration')

        self.eng.ban = broken
        out = self.run_sec(node, f'BAN {IP_A} 10')                   # ended the port thread before
        self.assertIn('error', out)

    def test_bans_list_and_detail(self):
        node = make_node_cli()
        self.eng.ban(IP_A, 600, reason='r1')
        self.eng.ban('192.0.2.0/24', 0, reason='net')
        self.assertIn('Active bans (2)', self.run_sec(node, 'BANS'))
        self.assertIn('Target  : ' + IP_A, self.run_sec(node, 'B ' + IP_A))     # abbreviation B = BANS
        detail = self.run_sec(node, 'BANS 192.0.2')
        self.assertIn('(network)', detail)
        self.assertIn('permanent', detail)

    def test_calls(self):
        node = make_node_cli()
        self.assertIn('empty', self.run_sec(node, 'CALLS'))
        self.assertIn('rejected on port 1 for 1h00', self.run_sec(node, 'CALL md2xyz-3 R 1 60 spam'))
        self.assertEqual(self.cfg[1], {'MD2XYZ': 2})
        self.assertIn('ignored on port 0,1', self.run_sec(node, 'CALL MD3ABC I'))
        self.assertIn('no such port', self.run_sec(node, 'CALL MD3ABC I 7'))
        self.assertNotIn(7, self.cfg)
        out = self.run_sec(node, 'C')
        self.assertIn('Call block list (3)', out)
        self.assertIn('reject', out)
        self.assertIn('unblocked on port 0,1', self.run_sec(node, 'CALL MD3ABC -'))
        self.assertIn('not blocked', self.run_sec(node, 'CALL MD3ABC -'))

    def test_call_patterns(self):
        """ R41 S6: wildcards in SEC CALL; a broad pattern needs a trailing '!' """
        node = make_node_cli()
        self.assertIn('rejected on port 0', self.run_sec(node, 'CALL md2* R 0'))
        self.assertEqual(self.cfg[0], {'MD2*': 2})
        self.assertIn('Invalid pattern', self.run_sec(node, 'CALL * R 0'))
        self.assertIn('Invalid pattern', self.run_sec(node, 'CALL MD1ABCDEFGH* R 0'))
        out = self.run_sec(node, 'CALL M* I 0')
        self.assertIn('fewer than 3 fixed characters', out)
        self.assertNotIn('M*', self.cfg[0])
        self.assertIn('ignored on port 0', self.run_sec(node, 'CALL M*! I 0'))
        self.assertEqual(self.cfg[0].get('M*'), 1)
        self.assertIn('unblocked on port 0', self.run_sec(node, 'CALL md2* - 0'))
        self.assertNotIn('MD2*', self.cfg[0])

    def test_events_and_traffic(self):
        node = make_node_cli()
        for _ in range(3):
            self.eng.report('axip', IP_A, 'crc_error', port_id=1)
        self.eng.pump()
        self.eng.count('axip', IP_A, rx=100, tx=50, port_id=1)
        out = self.run_sec(node, 'EV 2')
        self.assertIn('Events (last 2)', out)
        self.assertIn('CRC error', out)
        self.assertIn('Top IPs', self.run_sec(node, 'T'))
        self.assertIn('SEC BAN <ip|net>', self.run_sec(node, '?'))
        self.assertIn('unknown sub command', self.run_sec(node, 'XYZ'))

    def test_not_running(self):
        uninstall()
        self.assertIn('not running', self.run_sec(make_node_cli()))


class TestSecAllow(SecCliEnv):
    """ R39: SEC ALLOW - allow list per port """
    def test_allow_flow(self):
        node = make_node_cli(sysop=True)
        self.assertIn('No allow list set', self.run_sec(node, 'ALLOW'))
        out = self.run_sec(node, 'ALLOW 1 ON')
        self.assertIn('Allow list port 1', out)
        self.assertIn('connects only from the list', out)
        self.assertEqual(self.eng.call_allowed(1, 'MD1ABC'), 'reject')
        self.assertIn('MD1ABC', self.run_sec(node, 'ALLOW 1 ADD md1abc'))
        self.assertEqual(self.eng.call_allowed(1, 'MD1ABC-4'), '')
        self.run_sec(node, 'ALLOW 1 IGNORE')
        self.assertEqual(self.eng.call_allowed(1, 'MD9XYZ'), 'ignore')
        self.run_sec(node, 'ALLOW 1 NETROM ON')
        self.assertEqual(self.eng.call_allowed(1, 'MD9XYZ', 'l4'), 'ignore')
        self.assertIn('Error', self.run_sec(node, 'ALLOW 1 ADD *'))
        self.assertIn('is not on the allow list', self.run_sec(node, 'ALLOW 1 DEL MD9XYZ'))
        self.run_sec(node, 'ALLOW 1 DEL MD1ABC')
        out = self.run_sec(node, 'ALLOW')
        self.assertIn('list only', out)
        for line in out.split('\r'):
            self.assertLessEqual(len(line), 78)
            line.encode('ascii')
        self.run_sec(node, 'ALLOW 1 OFF')
        self.assertEqual(self.eng.call_allowed(1, 'MD9XYZ'), '')
        actions = [a.get('action') for a in self.eng._audit]
        self.assertIn('sec_port_allow', actions)

    def test_allow_telnet_port_refused(self):
        """ TestBBS point 8: SEC ALLOW on a Telnet port gives an error and stays off """
        node = make_node_cli(sysop=True)
        with patch('core.security.port_allow.port_type', side_effect=lambda pid: 'TELNET' if pid == 2 else ''):
            out = self.run_sec(node, 'ALLOW 2 ON')
        self.assertIn('Error', out)
        self.assertIn('TELNET', out)
        self.assertEqual(self.eng.call_allowed(2, 'MD9XYZ'), '')
        with patch('core.security.port_allow.port_type', return_value=''):
            out = self.run_sec(node, 'ALLOW 7 ON')
        self.assertIn('no such port', out)

    def test_allow_usage_and_rights(self):
        node = make_node_cli(sysop=True)
        self.assertIn('SEC ALLOW <port>', self.run_sec(node, 'ALLOW X'))
        self.assertIn('SEC ALLOW <port>', self.run_sec(node, 'ALLOW 1 FOO'))
        self.assertIn('Sysop login', self.run_sec(make_node_cli(sysop=False), 'ALLOW 1 ON'))


class TestSecCommandSet(unittest.TestCase):
    def test_lookup_and_lists(self):
        from cli.cli_const import CLI_DEF_CMD_NODE, CLI_DEF_CMD_SYSOP, CLI_DEF_CMD_ALL
        self.assertIn('SEC', CLI_DEF_CMD_NODE)
        self.assertIn('SEC', CLI_DEF_CMD_SYSOP)
        self.assertNotIn('SEC', CLI_DEF_CMD_ALL)               # never in 'no_login' of basic users
        node = make_node_cli()
        node._command_set = {k: (v[0], (lambda name: (lambda: name))(k), v[2], v[3])
                             for k, v in node._command_set.items()}
        node.get_allowed_cmds = lambda: list(node._command_set)
        for text, cmd in (('SEC', 'SEC'), ('SYS', 'SYS')):
            node._cmd = text.encode()
            self.assertEqual(node._find_cmd(), cmd)

    def test_rights_migration(self):
        from cfg.popt_config import POPT_CFG
        tab = POPT_CFG.right_level_tab
        self.assertIn('SEC', tab['basic']['with_login'])
        self.assertNotIn('SEC', tab['basic']['no_login'])
        self.assertGreaterEqual(POPT_CFG.get_security_cfg()['cli_rights'], 1)
        cfg = POPT_CFG.get_security_cfg()
        cfg['cli_rights'] = 0
        POPT_CFG.set_security_cfg(cfg)                         # never undone by a later save
        self.assertGreaterEqual(POPT_CFG.get_security_cfg()['cli_rights'], 1)


class TestViewHelpers(unittest.TestCase):
    def test_durations(self):
        self.assertEqual([cli_view.fmt_duration(s) for s in (0, 45, 600, 7500, 90000)],
                         ['perm.', '45s', '10m', '2h05', '1d01h'])
        self.assertEqual(cli_view.fmt_bytes(1234567), '1.2M')
        self.assertEqual(cli_view.cut('abcdef', 4), 'abc~')
        now = time.time()
        self.assertEqual(len(cli_view.fmt_time(now, now)), 5)


if __name__ == '__main__':
    unittest.main()
