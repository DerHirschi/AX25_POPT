import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 52 end to end (R40): the three parts of the station texts together, each with its real code -
the rule action text_variant of the automation (P52-3), the selection in cli/station_texts.py with the
configuration getter (P52-1/2) in a real node CLI session (C-text, info, bye), the TEXT command and the
File beacon lookup (P52-5). The single parts have their own tests; these look for breaks between them:
the call key, the order state > schedule > port > normal, a window over midnight, port '-'.
Invented calls and texts only.
"""
import unittest
from datetime import datetime as real_datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from automation.manager import AutomationManager
from cfg import station_text_cfg as SC
from cli import station_texts
from cli.cli_frontends.cliNODE import NodeCLI
from cli_fake import allowed_full
from schedule.tasks import BeaconTask

STAT = 'MD1NODE'
TEXTS = {}
for _v in ('', 'kurz', 'nacht', 'dx'):
    for _k in ('ctx', 'itx', 'btx'):
        TEXTS[station_texts.file_name(STAT, _k, _v)] = f'{_k} {_v or "normal"}'
CFG = {'variants': ['kurz', 'nacht', 'dx'],
       'port_variant': {0: 'kurz', 3: '-'},
       'schedule': [{'variant': 'nacht', 'from': '22:00', 'to': '06:00', 'days': 'all'}]}


def clock(hour, minute=0, day=22):
    class Fixed(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2026, 12, day, hour, minute)
    return patch('cli.station_texts.datetime', Fixed)


def rule_action(event, call, variant):
    """ the real executor of the rule action (automation/manager.py), without the whole manager """
    mgr = SimpleNamespace(_skip=MagicMock())
    AutomationManager._exec_text_variant(mgr, {'type': 'text_variant', 'call': call, 'variant': variant},
                                         event, {'id': 'r1'})
    return mgr._skip


class TestStationTextsEndToEnd(unittest.TestCase):
    def setUp(self):
        station_texts.set_active_variant(STAT, '')
        self.addCleanup(station_texts.set_active_variant, STAT, '')
        for target in ('cli.cli_main.cliMain.POPT_CFG.get_station_text_cfg',
                       'cli.cli_commands.cli_cmd_text.POPT_CFG.get_station_text_cfg'):
            p = patch(target, create=True, side_effect=lambda c: SC.normalize_station_text_cfg(CFG))
            p.start()
            self.addCleanup(p.stop)
        p = patch('cli.cli_main.cliMain.POPT_CFG.get_converse_cfg', return_value={'host_links': []})
        p.start()
        self.addCleanup(p.stop)

    def session(self, port_id=0, sysop=False):
        """ a node CLI session like test_station_texts_p52, the C-text is in the returned text """
        conn = MagicMock()
        conn.get_stat_cfg = {'stat_parm_Call': STAT}
        conn.my_call_str = STAT
        conn.to_call_str = 'MD4USR'
        conn.uid = 'P0-1'
        conn.own_port.port_id = port_id
        conn.is_link = False
        conn.bbs_connection = False
        conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=0,
                                           cli_sidestop=0, sys_pw='', sys_pw_parm=[], TYP='', Name='x',
                                           bbs_newUser=False)
        conn.own_port.popt_handler.get_routing_engine.return_value = None
        sent = []
        conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
        loader = patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', side_effect=lambda n: TEXTS.get(n, ''))
        loader.start()
        self.addCleanup(loader.stop)
        c = NodeCLI(conn)
        c._BaycomAuth_srv._is_auth = sysop
        c._encoding = ('UTF-8', 'ignore')
        c.rights_manager = MagicMock()
        c.rights_manager.get_allowed_cli_commands.return_value = allowed_full('NODE')
        c.rights_manager.is_cli_right.return_value = False
        c.rights_manager.sys_login_sysop.return_value = sysop     # E12.08: the SYS user here is an admin
        c.rights_manager.cli_right_named.side_effect = lambda *a, **k: c.rights_manager.is_cli_right(*a, **k)
        c.is_unproven_guest = lambda: False
        c.change_cli_state(0)
        c.cli_exec(b'')
        welcome = b''.join(sent).decode('utf-8', 'ignore')
        sent.clear()
        return c, sent, welcome

    @staticmethod
    def cmd(c, sent, line: bytes) -> str:
        sent.clear()
        c.cli_exec(line + b'\r')
        return b''.join(sent).decode('utf-8', 'ignore')

    # ---------------------------------------------------------------- order
    def test_port_then_schedule_then_rule(self):
        with clock(12):
            *_x, welcome = self.session()
            self.assertIn('ctx kurz', welcome)                  # port 0 -> kurz
        with clock(23, 30):
            *_x, welcome = self.session()
            self.assertIn('ctx nacht', welcome)                 # schedule beats the port
            self.assertFalse(rule_action('on', STAT.lower(), 'dx').called)
            c, sent, welcome = self.session()
            self.assertIn('ctx dx', welcome)                    # state beats the schedule
            self.assertIn('itx dx', self.cmd(c, sent, b'I'))    # info text follows too
            rule_action('off', STAT, 'dx')
            *_x, welcome = self.session()
            self.assertIn('ctx nacht', welcome)

    def test_window_over_midnight(self):
        for hour, minute, day, want in ((21, 59, 22, 'kurz'), (22, 0, 22, 'nacht'), (0, 30, 23, 'nacht'),
                                        (5, 59, 23, 'nacht'), (6, 0, 23, 'kurz')):
            with clock(hour, minute, day):
                *_x, welcome = self.session()
                self.assertIn(f'ctx {want}', welcome, (hour, minute))

    def test_port_off_beats_every_state(self):
        rule_action('on', STAT, 'dx')
        with clock(23):
            c, sent, welcome = self.session(port_id=3)
        self.assertNotIn('ctx ', welcome)                       # only the station ID, no C-text
        self.assertIn('itx dx', self.cmd(c, sent, b'I'))        # '-' is about the C-text only

    def test_bye_text_follows_the_state(self):
        rule_action('on', STAT, 'dx')
        with clock(12):
            c, sent, _ = self.session()
            self.assertIn('btx dx', self.cmd(c, sent, b'Q'))

    # ---------------------------------------------------------------- who wins
    def test_text_var_of_the_sysop_wins_over_the_rule_end(self):
        rule_action('on', STAT, 'dx')
        with clock(12):
            c, sent, _ = self.session(sysop=True)
            self.cmd(c, sent, b'TEXT VAR kurz')
            self.assertEqual(station_texts.get_active_variant(STAT), 'kurz')
            rule_action('off', STAT, 'dx')                      # not its variant any more: stays
            self.assertEqual(station_texts.get_active_variant(STAT), 'kurz')
            self.assertIn('state:kurz', self.cmd(c, sent, b'TEXT'))
            self.cmd(c, sent, b'TEXT VAR AUTO')
            self.assertEqual(station_texts.get_active_variant(STAT), '')

    def test_invalid_rule_variant_changes_nothing(self):
        skip = rule_action('on', STAT, '../x')
        self.assertTrue(skip.called)
        self.assertEqual(station_texts.get_active_variant(STAT), '')

    # ---------------------------------------------------------------- beacon
    def test_file_beacon_sees_the_same_state(self):
        rule_action('on', STAT, 'dx')
        self.assertEqual(BeaconTask._state_variant(STAT.lower()), 'dx')
        self.assertTrue(BeaconTask.variant_filename('bake.txt', 'dx').endswith('bake.dx.txt'))
        rule_action('off', STAT, 'dx')
        self.assertEqual(BeaconTask._state_variant(STAT), '')


if __name__ == '__main__':
    unittest.main()
