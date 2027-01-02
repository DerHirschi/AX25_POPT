import cli  # noqa: F401  (import order: avoids circular imports)
"""
R83-2 D5 (user 02.01., KOORDINATION>CORE-373/375): ANSI is sent per OWN station. Each station has the switch "Send
ANSI" (station config stat_parm_ansi, factory and missing = off); the peer's user DB 'ansi' yes/no overrides it,
'auto' follows it (on = as before: A in the peer's {..}, before it the stored software_str). A call without an own
station entry (borrowed config) counts as off. The peer sets its value with the CLI command ANSI ON/OFF/AUTO (like
LANG; a guest with a claimed call for this connection only), the sysop in the user DB window (station / on / off).
The A in the own {..} stays. Spec cli_station_ident_login.md 2.5. Calls MD<n>xxx.
Without the change: no switch (auto + A always sends ANSI), no command ANSI, no rights for it.
"""
import itertools
import unittest
from types import SimpleNamespace

from cli import cli_const
from fnc import ansi_strip as an
from cfg_tmpdir import TmpDataDirMixin
from cli_fake import make_cli

E = b'\x1b'
TXT = b'hi ' + E + b'[1;32mgreen' + E + b'[0m\r'
PLAIN = b'hi green\r'
IDS = {'A': '{PoPT-2.127.104-4A}', 'noA': '{PoPT-2.127.104-4}', 'none': ''}
STORED = {'A': '{PoPT-2.127.104-4A}', 'noA': '{TNN-1.79-4}', 'none': ''}


def conn(station, ansi='auto', ident='', stored='', **kw):
    stat = {} if station is None else {an.STAT_ANSI_KEY: station}
    c = SimpleNamespace(to_call_str='MD2AAA', is_link=False, pipe=None, bbs_connection=None, _stat_cfg=stat,
                        cli=SimpleNamespace(stat_identifier=SimpleNamespace(id_str=ident) if ident else None),
                        user_db_ent=SimpleNamespace(ansi=ansi, software_str=stored), notes=[])
    c._send_gui_QSO_sysMsg = c.notes.append
    c.__dict__.update(kw)
    return c


def expected(station, ansi, ident, stored):
    if ansi == 'yes':
        return True
    if ansi == 'no' or not station:
        return False
    return ident == 'A' if ident != 'none' else stored == 'A'


class TestCombinations(unittest.TestCase):
    def test_station_x_user_db_x_ident(self):
        """ every combination: own station on/off/missing x user DB auto/yes/no x {..} with A / without / none
        (then the stored software_str with A / without / none) """
        for station, ansi, ident, stored in itertools.product((True, False, None), ('auto', 'yes', 'no'),
                                                              IDS, STORED):
            want = expected(station, ansi, ident, stored)
            c = conn(station, ansi, IDS[ident], STORED[stored])
            with self.subTest(station=station, ansi=ansi, ident=ident, stored=stored):
                self.assertEqual(an.conn_shows_ansi(c), want)
                self.assertEqual(an.conn_text_out(c, TXT), TXT if want else PLAIN)

    def test_factory_off(self):
        from cfg.default_config import getNew_station_cfg
        self.assertIs(getNew_station_cfg()[an.STAT_ANSI_KEY], False)
        self.assertEqual(an.conn_text_out(conn(None, ident=IDS['A']), TXT), PLAIN)

    def test_borrowed_config_and_odd_values_are_off(self):
        """ a node/digi call without an own station entry uses a borrowed config: off, whatever it says """
        self.assertFalse(an.own_station_sends_ansi(conn(True, _stat_cfg_borrowed=True)))
        for odd in ('yes', 1, 'True', None):
            self.assertFalse(an.own_station_sends_ansi(conn(odd)), odd)
        self.assertFalse(an.own_station_sends_ansi(SimpleNamespace()))          # no config at all
        self.assertTrue(an.own_station_sends_ansi(conn(True)))

    def test_pure_table_default_is_on(self):
        """ the 2.5 table without a station argument reads as before (station on) """
        self.assertTrue(an.peer_shows_ansi('auto', IDS['A']))
        self.assertFalse(an.peer_shows_ansi('auto', IDS['A'], '', False))
        self.assertTrue(an.peer_shows_ansi('yes', '', '', False))

    def test_broken_entry_is_off(self):
        class Bad:
            @property
            def ansi(self):
                raise RuntimeError('x')
        c = conn(True, ident=IDS['A'])
        c.user_db_ent = Bad()
        self.assertFalse(an.conn_shows_ansi(c))
        self.assertEqual(an.conn_text_out(c, TXT), PLAIN)

    def test_own_id_keeps_a(self):
        """ the A in the own {..} says PoPT can show ANSI - it stays whatever the switch says """
        from cli import cliStationIdent as csi
        self.assertTrue(csi.get_station_id_obj('{PoPT-2.127.104-4DCLA}').ansi)
        self.assertEqual(getattr(csi, 'STAT_ANSI_KEY', None), None)       # the ID builder reads no such switch


class TestLoad(unittest.TestCase):
    def test_old_station_file_gets_off(self):
        """ a station stored before D5 has no key: loaded it is off (typed record from the defaults) """
        import cfg.popt_config as pc
        from cfg.default_config import getNew_station_cfg
        rec = pc._typed_record(getNew_station_cfg(), {'stat_parm_Call': 'MD1AAA'}, 'test')
        self.assertIs(rec[an.STAT_ANSI_KEY], False)
        rec = pc._typed_record(getNew_station_cfg(), {'stat_parm_Call': 'MD1AAA', an.STAT_ANSI_KEY: 'yes'}, 'test')
        self.assertIs(rec[an.STAT_ANSI_KEY], False)                         # odd type: the default


class TestCommand(unittest.TestCase):
    def setUp(self):
        self.c, self.sent = make_cli('NODE')
        self.conn = self.c._connection
        self.conn.__dict__['_stat_cfg'] = {an.STAT_ANSI_KEY: True}
        self.ue = self.conn.user_db_ent
        self.ue.ansi = 'auto'
        self.c.cli_exec(b'')                    # the greeting first (as tests/test_cli_tnn_cmds)

    def run_line(self, line: bytes) -> str:
        self.sent.clear()
        self.c.cli_exec(line + b'\r')
        return b''.join(self.sent).decode('utf-8', 'replace')

    def test_on_off_auto_stored(self):
        for arg, want in ((b'OFF', 'no'), (b'on', 'yes'), (b'AUTO', 'auto')):
            out = self.run_line(b'ANSI ' + arg)
            if arg == b'on':
                out = self.run_line(b'j')                   # ON is kept only with J / Y (CORE-380)
            self.assertEqual(self.ue.ansi, want, out)
            self.assertNotIn('connection only', out)
        self.assertNotIn(an.ANSI_SESSION_KEY, self.conn.__dict__)

    def test_show_state_and_now(self):
        self.ue.ansi = 'no'
        out = self.run_line(b'ANSI')
        self.assertIn('ANSI to you: off - now: off', out)
        self.assertEqual(self.ue.ansi, 'no')
        self.ue.ansi = 'yes'
        self.assertIn('ANSI to you: on - now: on', self.run_line(b'ANSI'))

    # CORE-380 (user 02.01.): ANSI ON only for a try - probe in colour, question without ANSI, J / Y keeps it
    def on(self):
        self.conn.__dict__['_stat_cfg'] = {an.STAT_ANSI_KEY: False}
        self.ue.ansi = 'no'
        self.assertFalse(an.conn_shows_ansi(self.conn))
        return self.run_line(b'ANSI ON')

    def test_on_probe_then_question_without_ansi(self):
        out = self.on()
        probe = out.index('\x1b[1;32mANSI test: green bold\x1b[0m')
        hint = out.index('Do you see characters like ESC[ or [1;32m now? Then your terminal has no ANSI.')
        question = out.index('Keep it with J or Y - any other input switches ANSI off again.')
        self.assertLess(probe, hint)                                # probe, hint, question (CORE-379 + 380)
        self.assertLess(hint, question)
        self.assertNotIn('\x1b', out[hint:])
        self.assertEqual(out.count('\x1b'), 2)
        self.assertNotIn('\x1b', out[question:])
        self.assertEqual(self.ue.ansi, 'no')                       # nothing stored yet
        self.assertTrue(an.conn_shows_ansi(self.conn))              # the filter follows the value on try
        self.assertEqual(an.conn_text_out(self.conn, TXT), TXT)

    def test_j_and_y_store(self):
        for answer in (b'J', b'y', b' Y '):
            self.on()
            out = self.run_line(answer)
            self.assertIn('ANSI to you: on - stored.', out)
            self.assertEqual(self.ue.ansi, 'yes', answer)
            self.assertNotIn(an.ANSI_SESSION_KEY, self.conn.__dict__)
            self.assertFalse(self.c.ansi_probe_open())
            self.assertTrue(an.conn_shows_ansi(self.conn))

    def test_other_input_goes_back_and_never_runs(self):
        for answer in (b'N', b'', b'JA', b'ANSI OFF', b'MH', b'BYE'):
            self.on()
            out = self.run_line(answer)
            self.assertIn('ANSI back as before, nothing stored.', out, answer)
            self.assertEqual(self.ue.ansi, 'no', answer)
            self.assertNotIn(an.ANSI_SESSION_KEY, self.conn.__dict__)
            self.assertFalse(an.conn_shows_ansi(self.conn))
            self.assertNotIn('ANSI to you:', out)                   # ANSI OFF did not run
            self.assertNotEqual(self.c._crone_state_index, 100)    # BYE did not run
            self.assertEqual(self.run_line(b'ANSI').count('ANSI to you: off'), 1)   # the next line runs again

    def test_no_answer_and_disconnect_store_nothing(self):
        self.on()
        self.c._ansi_probe_cron()                                   # within ANSI_PROBE_S: still open
        self.assertTrue(self.c.ansi_probe_open())
        before, _t0 = self.conn.__dict__['_ansi_probe']
        self.conn.__dict__['_ansi_probe'] = (before, _t0 - 10 ** 4)
        self.sent.clear()
        self.c._ansi_probe_cron()
        self.assertIn('ANSI back as before', b''.join(self.sent).decode())
        self.assertFalse(an.conn_shows_ansi(self.conn))
        self.on()                                                   # a disconnect: the connection goes, the entry
        self.assertEqual(self.ue.ansi, 'no')                        # was never written

    def test_guest_keeps_for_the_session(self):
        self.c.call_unproven = lambda: True
        self.conn.__dict__[an.ANSI_SESSION_KEY] = 'no'
        self.on()
        out = self.run_line(b'n')
        self.assertEqual(self.conn.__dict__[an.ANSI_SESSION_KEY], 'no')     # the guest's value before
        self.run_line(b'ANSI ON')
        out = self.run_line(b'y')
        self.assertIn('for this connection only', out)
        self.assertEqual(self.conn.__dict__[an.ANSI_SESSION_KEY], 'yes')
        self.assertEqual(self.ue.ansi, 'no')

    def test_converse_answer_never_into_the_channel(self):
        from unittest import mock
        from cli.cli_frontends.cliConv import ConverseCLI
        cv = ConverseCLI.__new__(ConverseCLI)
        cv.__dict__.update(_left=False, _raw_input=b'j\r', _connection=SimpleNamespace(), _line_buf=b'')
        cv._connection.cli = cv
        cv._prev_cli = mock.MagicMock()
        cv._prev_cli.ansi_probe_line.return_value = True
        cv._get_lines = lambda raw: [b'j']
        cv._engine_cmd = mock.MagicMock()
        cv._s1()
        cv._prev_cli.ansi_probe_line.assert_called_once_with(b'j')
        cv._engine_cmd.assert_not_called()

    def test_no_probe_without_on(self):
        for line in (b'ANSI OFF', b'ANSI AUTO', b'ANSI', b'ANSI MAYBE'):
            self.ue.ansi = 'yes' if line == b'ANSI' else 'auto'
            out = self.run_line(line)
            self.assertNotIn('\x1b', out, line)
            self.assertNotIn('ANSI test', out, line)
            self.assertFalse(self.c.ansi_probe_open())

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            texts = [get_strTab(k, lang) for k in ('cli_ansi_question', 'cli_ansi_probe', 'cli_ansi_kept',
                                                   'cli_ansi_back', 'cli_ansi_hint')]
            self.assertIn('J', texts[0], lang)
            self.assertIn('Y', texts[0], lang)
            self.assertIn('ESC[', texts[4], lang)
            self.assertNotIn('\x1b', ''.join(texts), lang)
        for key in ('cli_ansi_question', 'cli_ansi_probe', 'cli_ansi_hint'):
            self.assertEqual(len({get_strTab(key, lang) for lang in range(11)}), 11, key)

    def test_bad_argument_gives_the_usage(self):
        out = self.run_line(b'ANSI MAYBE')
        self.assertIn('ANSI ON / OFF / AUTO', out)
        self.assertEqual(self.ue.ansi, 'auto')

    def test_guest_for_this_connection_only(self):
        """ U3: a claimed call (telnet guest) never writes the entry - the filter reads the session value """
        self.c.call_unproven = lambda: True
        out = self.run_line(b'ANSI OFF')
        self.assertIn('for this connection only', out)
        self.assertEqual(self.ue.ansi, 'auto')
        self.assertEqual(self.conn.__dict__[an.ANSI_SESSION_KEY], 'no')
        peer = conn(True, 'yes', IDS['A'])
        peer.__dict__[an.ANSI_SESSION_KEY] = 'no'
        self.assertEqual(an.conn_text_out(peer, TXT), PLAIN)
        peer.__dict__[an.ANSI_SESSION_KEY] = 'yes'
        peer.user_db_ent.ansi = 'no'
        self.assertEqual(an.conn_text_out(peer, TXT), TXT)

    def test_in_help(self):
        self.assertIn('ANSI', self.c._command_set)


class TestRights(unittest.TestCase):
    def test_default_lists_like_lang(self):
        for name in ('CLI_DEF_CMD_NODE', 'CLI_DEF_CMD_SYSOP', 'CLI_DEF_CMD_BOX', 'CLI_DEF_CMD_MCAST',
                     'CLI_DEF_CMD_ALL', 'CLI_GUEST_CMDS'):
            lst = getattr(cli_const, name)
            self.assertEqual('ANSI' in lst, 'LANG' in lst, name)
            self.assertIn('ANSI', lst, name)
        self.assertNotIn('ANSI', cli_const.CLI_TELNET_GUEST_CMDS)        # LANG is not there either
        self.assertNotIn('LANG', cli_const.CLI_TELNET_GUEST_CMDS)

    def test_migration_versions(self):
        table = {e[0]: e for e in cli_const.CLI_RIGHTS_MIGRATION}
        self.assertEqual(table[26][1:3], ('no_login', ['ANSI']))
        self.assertEqual(len(table[26]), 3)                                # basic and extended
        self.assertEqual(table[27][1:], ('no_login', ['ANSI'], ('guest', 'admin')))

    def test_short_form_no_collision(self):
        """ TNN has no command AN...; in PoPT the prefix AN is ANSI only """
        from cli_fake import resolve
        for typ in ('NODE', 'SYSOP', 'BOX'):
            c, _sent = make_cli(typ)
            self.assertEqual(resolve(c, 'ANSI'), 'ANSI', typ)
            self.assertEqual(resolve(c, 'AN'), 'ANSI', typ)
            self.assertEqual([k for k in c._command_set if k.startswith('AN')], ['ANSI'], typ)


class TestStoredLevels(TmpDataDirMixin, unittest.TestCase):
    def test_old_levels_get_ansi(self):
        """ stored levels of an older PoPT (versions 1-25 done): basic, extended, guest and an enumerated admin get
        ANSI once; an own level and telnet_guest (no LANG there) stay as they are """
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        tab = cfg.right_level_tab
        for level in ('basic', 'extended', 'guest'):
            tab[level]['no_login'] = [c for c in tab[level]['no_login'] if c != 'ANSI']
        tab['admin'] = {'no_login': ['LANG'], 'with_login': []}
        tab['sysop_own'] = {'no_login': ['LANG'], 'with_login': []}
        cfg._config['cli_rights'] = 25
        cfg.save_MAIN_CFG_to_file()
        cfg = Main_CFG()
        tab = cfg.right_level_tab
        for level in ('basic', 'extended', 'guest', 'admin'):
            self.assertIn('ANSI', tab[level]['no_login'], level)
        self.assertNotIn('ANSI', tab['sysop_own']['no_login'])
        self.assertNotIn('ANSI', tab['telnet_guest']['no_login'])
        self.assertEqual(cfg.get_CFG_by_key('cli_rights'), 27)

if __name__ == '__main__':
    unittest.main()
