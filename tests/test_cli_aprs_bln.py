import cli  # noqa: F401
"""N128 ABLN / ABTX at the node and BBS prompt (cli/cli_commands/cli_cmd_aprsBln.py, DEV-Rechte), and the rights:
default lists, the migration (ABLN also for guest, ABTX not) and the 'air' tag. Counter-checks throughout."""
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from cli_fake import make_cli
from cli.cli_commands import cli_cmd_aprsBln as mod
from ax25aprs.aprs_bln_tx import BlnError


def board_line(call, bln, text, age_s=0, fmt='bulletin'):
    return {'from': call, 'bln_id': bln, 'message_text': text, 'format': fmt, 'unread': True,
            'last_rx': datetime.fromtimestamp(time.time() - age_s)}


class FakeService:
    def __init__(self):
        self.calls = []

    def user_start(self, *args):
        self.calls.append(('start',) + args)
        call, bid, group, text, proven = args[:5]
        if not proven:
            raise BlnError('unproven')
        return 'started', {'call': call.split('-')[0], 'id': bid, 'group': group, 'text': text, 'ports': [1],
                           'started': time.time(), 'duration_min': 240, 'interval_min': 30, 'active': True}

    def user_stop(self, *args):
        self.calls.append(('stop',) + args)

    first_at = 1_900_000_000.0

    def first_frame_at(self):
        return self.first_at

    def user_delete(self, *args):
        self.calls.append(('delete',) + args)
        raise BlnError('active')

    def user_list(self, call):
        return []


def make(typ='NODE', unproven=False, board=()):
    c, _ = make_cli(typ, call='MD2ABC-7')
    aprs = SimpleNamespace(aprs_sms=SimpleNamespace(aprs_msg_pool={'bulletin': list(board)}), bln=FakeService())
    c._port_handler.get_aprs_ais.return_value = aprs
    c._aprs_bln_cmds._popt_handler = c._port_handler
    c.call_unproven = lambda: unproven
    return c, aprs


def run(c, method, *words) -> str:
    c._parameter = [w.encode() for w in words]
    out = getattr(c._aprs_bln_cmds, method)()
    return out.decode() if isinstance(out, bytes) else out


class TestAbln(unittest.TestCase):
    BOARD = [board_line('MD3DEF', 'BLN2CLUB', 'Meeting moved', 600),
             board_line('MD2ABC-1', 'BLN3', 'Yagi wanted', 60),
             board_line('MD1XYZ-1', 'BLNA', 'Fieldday ' + 'x' * 60, 3000, 'announcement'),
             board_line('MD4GHI', 'BLN1', 'evil\x1b[2Jtext\xff', 30)]

    def test_list_newest_first_79_columns(self):
        c, aprs = make(board=self.BOARD)
        rows = [r for r in run(c, 'cmd_abln').split('\r') if r]
        self.assertEqual(rows[0].split()[1], 'MD4GHI')
        self.assertTrue(all(len(r) <= 79 for r in rows))
        self.assertEqual(len([r for r in rows if r.startswith(' ')]), 2)    # the long word is broken, not cut (A3)
        self.assertNotIn('\x1b', ''.join(rows))
        self.assertTrue(all(p['unread'] for p in aprs.aprs_sms.aprs_msg_pool['bulletin']))   # read marks stay

    def test_filters(self):
        c, _ = make(board=self.BOARD)
        self.assertEqual([r.split()[1] for r in run(c, 'cmd_abln', 'G', 'CLUB').split('\r') if r], ['MD3DEF'])
        self.assertEqual([r.split()[1] for r in run(c, 'cmd_abln', 'A').split('\r') if r.strip()
                          and not r.startswith('    ')], ['MD1XYZ-1'])
        self.assertEqual([r.split()[1] for r in run(c, 'cmd_abln', 'MD2ABC').split('\r') if r], ['MD2ABC-1'])
        self.assertEqual(len([r for r in run(c, 'cmd_abln', '1').split('\r') if r]), 1)
        self.assertIn('1..100', run(c, 'cmd_abln', '101'))
        # Security N128 SOLL 1: Unicode digits are no count (no ValueError), they are a call filter
        self.assertIn('no bulletins', run(c, 'cmd_abln', '\u00b2'))

    def test_unproven_reads_but_not_my(self):
        c, _ = make(unproven=True, board=self.BOARD)
        self.assertIn('MD3DEF', run(c, 'cmd_abln'))
        self.assertIn('not proven', run(c, 'cmd_abln', 'MY'))
        c2, _ = make(board=self.BOARD)
        self.assertIn('no own bulletins', run(c2, 'cmd_abln', 'MY'))


class TestAbtx(unittest.TestCase):
    def test_start_goes_through_the_core_with_the_connection_values(self):
        c, aprs = make()
        out = run(c, 'cmd_abtx', '3', 'Looking', 'for', 'a', 'yagi')
        self.assertIn('BLN3 started, from MD2ABC on port 1', out)
        call, bid, group, text, proven, ports_ok, via, hours = aprs.bln.calls[0][1:9]
        self.assertEqual((call, bid, group, text, proven, via, hours),
                         ('MD2ABC-7', '3', '', 'Looking for a yagi', True, 'MD1NODE', None))
        self.assertTrue(all(len(r) <= 79 for r in out.split('\r')))

    def test_unproven_refused_by_the_core(self):
        c, aprs = make(unproven=True)
        self.assertIn('not proven', run(c, 'cmd_abtx', '3', 'x'))
        self.assertFalse(aprs.bln.calls[0][5])          # the CLI hands proven=False on

    def test_hours_group_stop_delete_and_errors(self):
        c, aprs = make()
        run(c, 'cmd_abtx', 'A', 'Fieldday', '/H5')
        self.assertEqual(aprs.bln.calls[-1][4], 'Fieldday')
        self.assertEqual(aprs.bln.calls[-1][8], 5)
        run(c, 'cmd_abtx', '2club', 'Meeting')
        self.assertEqual(aprs.bln.calls[-1][2:4], ('2', 'CLUB'))
        self.assertIn('stopped', run(c, 'cmd_abtx', 'STOP', '3'))
        self.assertIn('stop the line first', run(c, 'cmd_abtx', 'DEL', '3'))
        self.assertIn('needs a letter', run(c, 'cmd_abtx', 'BLN10', 'x'))   # A9: the reason, not only 'refused'
        self.assertIn('Syntax', run(c, 'cmd_abtx', '3'))
        run(c, 'cmd_abtx', '3', 'Hello', '/H\u00b2')            # no ValueError: '/H²' stays text
        self.assertEqual(aprs.bln.calls[-1][4], 'Hello /H\u00b2')
        self.assertIsNone(aprs.bln.calls[-1][8])

    def test_ports_ok_is_user_may_send(self):
        c, aprs = make()
        run(c, 'cmd_abtx', '3', 'x')
        ports_ok = aprs.bln.calls[0][6]
        with patch.object(mod, '_user_may_send', return_value=False):
            self.assertFalse(ports_ok(1))
        with patch.object(mod, '_user_may_send', return_value=True):
            self.assertTrue(ports_ok(1))


class TestRights(unittest.TestCase):
    def test_default_lists(self):
        from cli.cli_const import CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST, CLI_DEF_CMD_SYSOP
        for lst in (CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX):
            self.assertIn('ABLN', lst)
            self.assertIn('ABTX', lst)
        for lst in (CLI_DEF_CMD_MCAST, CLI_DEF_CMD_SYSOP):
            self.assertNotIn('ABLN', lst)
            self.assertNotIn('ABTX', lst)

    def test_guest_reads_only(self):
        from cli.cli_const import CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS
        self.assertIn('ABLN', CLI_GUEST_CMDS)
        self.assertNotIn('ABTX', CLI_GUEST_CMDS)
        self.assertNotIn('ABLN', CLI_TELNET_GUEST_CMDS)

    def test_migration_adds_only_abln_abtx(self):
        """ a stored level table of version 18 gets ABLN (and ABTX for basic/extended); nothing else changes """
        from cfg.default_config import getNew_RightLevelTab
        from cfg.popt_config import POPT_CFG
        tab = getNew_RightLevelTab()
        for level in tab.values():
            level['no_login'] = [c for c in level['no_login'] if c not in ('ABLN', 'ABTX')]
        before = {name: list(level['no_login']) for name, level in tab.items()}
        cfg = POPT_CFG
        saved = (cfg._config.get('right_level_tab'), cfg._config.get('cli_rights'))
        try:
            cfg._config['right_level_tab'], cfg._config['cli_rights'] = tab, 18
            cfg._migrate_cli_rights()
            after = cfg._config['right_level_tab']
        finally:
            cfg._config['right_level_tab'], cfg._config['cli_rights'] = saved
        for name in before:
            added = [c for c in after[name]['no_login'] if c not in before[name]]
            want = {'basic': ['ABLN', 'ABTX'], 'extended': ['ABLN', 'ABTX'], 'guest': ['ABLN']}.get(name, [])
            with self.subTest(level=name):
                self.assertEqual(sorted(added), want)
                self.assertEqual([c for c in after[name]['no_login'] if c in before[name]], before[name])

    def test_abtx_is_an_air_command(self):
        from core.rights.registry import TAG_AIR, TAG_APRS, CLI_TAGS
        self.assertIn('ABTX', CLI_TAGS[TAG_AIR])
        self.assertNotIn('ABLN', CLI_TAGS[TAG_AIR])
        self.assertIn('ABLN', CLI_TAGS[TAG_APRS])          # reading, like AMSGS

    def test_reach_per_frontend_like_achat(self):
        """ the table entry follows ACHAT (deny USER/MCAST), the reach comes from the default lists above """
        for typ in ('NODE', 'BOX', 'MCAST', 'SYSOP'):
            c, _ = make_cli(typ)
            with self.subTest(cli=typ):
                self.assertEqual('ABTX' in c.command_set, 'ACHAT' in c.command_set)
                self.assertEqual('ABLN' in c.command_set, 'ACHAT' in c.command_set)


class TestHelpPerRole(unittest.TestCase):
    """ KOORDINATION 26.12.: HELP, HELP ALL and ? show ABLN/ABTX exactly where the dispatcher runs them:
    guest ABLN only, user and sysop both (NODE, BOX); MCAST and SYSOP neither """
    def test_help_and_dispatcher_per_role(self):
        import test_cli_help_rights_r66 as H
        want = {'guest': {'ABLN'}, 'user': {'ABLN', 'ABTX'}, 'sysop': {'ABLN', 'ABTX'}}
        for typ in H.FRONTENDS:
            for role in H.ROLES:
                c = H.make(typ, role)
                exp = want[role] if typ in ('NODE', 'BOX') else set()
                with self.subTest(cli=typ, role=role):
                    ours = {'ABLN', 'ABTX'}
                    self.assertEqual(H.runnable(typ, role) & ours, exp)
                    self.assertEqual(H.help_short_names(c) & ours, exp)
                    self.assertEqual(H.help_all_names(c) & ours, exp)
                    self.assertEqual(H.shelp_names(c) & ours, exp)
                    for cmd in ours - exp:                  # counter-check: HELP <cmd> gives no page
                        self.assertNotIn('ABTX [', H.ask(c, 'cmd_help', cmd))


class TestWantedGroupsA11(unittest.TestCase):
    """ SPEC_CODE_ABGLEICH_R66 A11 (spec 6.1): ABLN, ABLN A and ABLN <call> show the wanted lines only; ABLN G
    shows its group in any case """
    BOARD = [board_line('MD3DEF', 'BLN2CLUB', 'Club meeting', 600),
             board_line('MD3DEF', 'BLN4WX', 'Storm warning', 500),
             board_line('MD3DEF', 'BLN5', 'General line', 400),
             board_line('MD3DEF', 'BLNA', 'Fieldday', 300, 'announcement')]

    def _ids(self, out):
        return sorted(r.split()[2] for r in out.split('\r') if r.strip() and not r.startswith('  '))

    def _run(self, *words, groups=frozenset({'WX'})):
        c, _ = make(board=self.BOARD)
        with patch('ax25aprs.aprs_msg_store.bln_groups', return_value=groups):
            return self._ids(run(c, 'cmd_abln', *words))

    def test_call_and_announcements_keep_the_wanted_groups(self):
        self.assertEqual(self._run('MD3DEF'), ['BLN4WX', 'BLN5', 'BLNA'])
        self.assertEqual(self._run(), ['BLN4WX', 'BLN5', 'BLNA'])
        self.assertEqual(self._run('A'), ['BLNA'])
        self.assertEqual(self._run('2', 'MD3DEF'), ['BLN5', 'BLNA'])        # count before the call

    def test_g_shows_its_group_in_any_case(self):
        self.assertEqual(self._run('G', 'CLUB'), ['BLN2CLUB'])

    def test_counter_check_no_groups_means_all(self):
        self.assertEqual(self._run('MD3DEF', groups=frozenset()), ['BLN2CLUB', 'BLN4WX', 'BLN5', 'BLNA'])


class TestFirstFrameA10(unittest.TestCase):
    """ SPEC_CODE_ABGLEICH_R66 A10 (spec 6.2, 10.1): the answer names the time of the first frame """
    def test_answer_has_the_time_of_the_first_frame(self):
        c, aprs = make()
        out = run(c, 'cmd_abtx', '3', 'Looking', 'for', 'a', 'yagi')
        want = time.strftime('%H:%M', time.localtime(aprs.bln.first_at))
        self.assertIn(f'first frame at {want}, every 30 min until', out)
        self.assertEqual(len([r for r in out.split('\r') if r]), 2)
        self.assertTrue(all(len(r) <= 79 for r in out.split('\r')))

    def test_core_without_the_time_keeps_the_answer(self):
        c, aprs = make()
        aprs.bln.first_frame_at = lambda: (_ for _ in ()).throw(AttributeError('old core'))
        out = run(c, 'cmd_abtx', '3', 'x')
        self.assertIn('BLN3 started', out)
        self.assertIn('first frame at --:--', out)


class TestWrongIdA9(unittest.TestCase):
    """ SPEC_CODE_ABGLEICH_R66 A9 (spec 6.2): a wrong id gives its reason, nothing reaches the core """
    def test_each_parse_id_error_has_its_reason(self):
        c, aprs = make()
        for word, want in (('BLN10', 'a group needs a letter'), ('!', 'invalid id'), ('AB', 'a group only after a digit id'),
                           ('210', 'a group needs a letter'), ('{', 'invalid id')):
            with self.subTest(word=word):
                out = run(c, 'cmd_abtx', word, 'x')
                self.assertIn(want, out)
                self.assertNotIn('refused', out)
                self.assertTrue(all(len(r) <= 79 for r in out.split('\r')))
        for word in ('STOP', 'DEL'):
            self.assertIn('invalid id', run(c, 'cmd_abtx', word, '!'))
        self.assertEqual(aprs.bln.calls, [])

    def test_every_reason_of_the_rules_is_mapped(self):
        """ counter-check: every fixed BlnError text of parse_id and aprs_bln_users has a CLI reason """
        import ast
        import inspect
        from ax25aprs import aprs_bln_tx, aprs_bln_users
        texts = {n.args[0].value for n in ast.walk(ast.parse(inspect.getsource(aprs_bln_tx.parse_id)))
                 if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == 'BlnError'}
        texts |= {v for k, v in vars(aprs_bln_users).items() if k.startswith('R_') and k != 'R_TEXT'}
        self.assertTrue(texts)
        for text in sorted(texts):
            with self.subTest(text=text):
                self.assertNotEqual(mod._reason(text), 'refused')
        self.assertEqual(mod._reason('something new'), 'refused')     # unknown: no internal text leaks


class TestWrapA3(unittest.TestCase):
    def test_long_word_is_broken_not_cut(self):
        """ SPEC_CODE_ABGLEICH_R66 A3 (spec 6.1): a word longer than the room of a row goes on, nothing is lost """
        from cli.cli_commands.cli_cmd_aprsBln import wrap_row
        head = 'x' * 27
        word = ''.join(chr(65 + n % 26) for n in range(67))
        rows = wrap_row(head, 'go ' + word)
        self.assertTrue(all(len(r) <= 79 for r in rows))
        self.assertEqual(''.join(r[27:] for r in rows).replace(' ', ''), 'go' + word)
        self.assertEqual(wrap_row(head, 'short text'), [head + 'short text'])     # counter-check


if __name__ == '__main__':
    unittest.main()
