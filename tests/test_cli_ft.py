"""CLI command FT (DEV-FileTransfer F5.3): rights (SYS login and file_sysop, fail closed), list, details,
open questions, history, stale numbers, plain lines of at most 79 characters, control (P, A, W) and
answers (J, N, M)."""
import unittest
from unittest.mock import MagicMock, patch

from ax25.ax25_ft import ft_ask
from cfg.log_helpers import Throttle

from cli.cli_commands import cli_cmd_ft as ftc
from cli_fake import make_cli


def row(key, ch=1, direction='TX', call='MD1ABC', name='karte.png', state='ft_st_run', **kw):
    base = dict(key=key, ch=ch, dir=direction, call=call, direct=True, target='', name=name, proto='DIDADIT',
                pct=40.0, done=400, size=1000, spent=10.0, left=15.0, baud=1200.0, bar='x', rest='0:15',
                state=state, ask=None, wait=0, port_id=0, port_name='', can_pause=True, can_abort=True)
    base.update(kw)
    return base


ASK = dict(ask_id=7, call='MD2XYZ', direct=True, name='log.txt', size=2048, proto='DIDADIT', ch_index=3,
           port_id=0, created=0.0, remaining=42, timeout_s=60)
HIST = [dict(time=1766300000, dir='RX', call='MD3QRM', direct=True, name='a.bin', proto='YAPP', size=10,
             result='REFUSED', reason='not accepted', path='')]


class FtCase(unittest.TestCase):
    def setUp(self):
        self.rows = [row(101), row(102, ch=2, direction='RX', call='MD2XYZ', name='bild.jpg')]
        self.asks = [dict(ASK)]
        self.hist = list(HIST)
        patches = (patch.object(ftc.ft_status, 'active_rows', side_effect=lambda conns: list(self.rows)),
                   patch.object(ftc.ft_ask, 'pending', side_effect=lambda: [dict(a) for a in self.asks]),
                   patch.object(ftc.ft_history, 'entries', side_effect=lambda: list(self.hist)))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def cli(self, sys_login=True, right=True, typ='NODE'):
        c, _ = make_cli(typ, sysop=sys_login)
        c.rights_manager.is_cli_right.return_value = right
        return c

    @staticmethod
    def run_ft(c, *words):
        c._parameter = [w.encode() for w in words]
        return c._ft_cmds.cmd_ft()

    def assertPlain(self, out):
        for line in out.split('\r'):
            self.assertLessEqual(len(line), 79, line)
            self.assertTrue(all(ch == ' ' or ch.isprintable() for ch in line), line)


class TestRights(FtCase):
    def test_sys_login_and_file_sysop_needed(self):
        for sys_login, right in ((False, False), (False, True), (True, False)):
            c = self.cli(sys_login, right)
            out = self.run_ft(c)
            self.assertIn('file_sysop', out, (sys_login, right))
            self.assertNotIn('MD1ABC', out)
        out = self.run_ft(self.cli(True, True))
        self.assertIn('MD1ABC', out)

    def test_right_is_asked_for_file_sysop(self):
        c = self.cli()
        self.run_ft(c)
        self.assertEqual(c.rights_manager.is_cli_right.call_args[0][1], 'file_sysop')

    def test_error_in_rights_check_denies(self):
        c = self.cli()
        c.rights_manager.is_cli_right.side_effect = RuntimeError('db gone')
        self.assertIn('file_sysop', self.run_ft(c))
        c = self.cli()
        c.sysop_right = None
        self.assertIn('file_sysop', self.run_ft(c))
        c = self.cli()
        c.sysop_right = MagicMock(side_effect=ValueError('broken'))
        with patch.object(ftc, 'FT_CLI_LOG_THROTTLE', Throttle()), self.assertLogs(ftc.logger, 'ERROR') as logs:
            self.assertIn('file_sysop', self.run_ft(c))
        self.assertIn('rights check failed', logs.output[0])

    def test_unreadable_connections_are_logged(self):
        c = self.cli()
        c._ft_cmds._popt_handler = MagicMock()
        c._ft_cmds._popt_handler.get_all_connections.side_effect = RuntimeError('gone')
        with patch.object(ftc, 'FT_CLI_LOG_THROTTLE', Throttle()), self.assertLogs(ftc.logger, 'ERROR') as logs:
            self.assertEqual(c._ft_cmds._connections(), {})
        self.assertIn('connections not readable', logs.output[0])

    def test_only_after_sys_login_in_allowed_list(self):
        for typ in ('NODE', 'SYSOP', 'BOX'):
            c = self.cli(sys_login=False, typ=typ)
            c.rights_manager.get_allowed_cli_commands.return_value = list(c._command_set)   # level 'all'
            self.assertNotIn('FT', c.get_allowed_cmds(), typ)
            c = self.cli(typ=typ)
            self.assertIn('FT', c.get_allowed_cmds(), typ)


class TestShow(FtCase):
    def test_list(self):
        c = self.cli()
        for out in (self.run_ft(c), self.run_ft(c, 'l')):
            lines = [line for line in out.split('\r') if line]
            self.assertEqual(len(lines), 3)
            self.assertTrue(lines[1].startswith('1 '))
            self.assertIn('MD1ABC', lines[1])
            self.assertTrue(lines[2].startswith('2 '))
            self.assertIn('RX', lines[2])
            self.assertPlain(out)
        self.rows = []
        self.assertIn('No active transfers', self.run_ft(c))

    def test_info_by_number_of_the_last_list(self):
        c = self.cli()
        self.assertIn('run FT L first', self.run_ft(c, 'I', '1'))
        self.run_ft(c, 'L')
        out = self.run_ft(c, 'I', '2')
        self.assertIn('bild.jpg', out)
        self.assertIn('MD2XYZ', out)
        self.assertPlain(out)
        for bad in ('0', '3', 'x', '\u00b2', '\u0661', '9' * 5000):
            self.assertIn('run FT L first', self.run_ft(c, 'I', bad))

    def test_finished_transfer_is_no_longer_active(self):
        c = self.cli()
        self.run_ft(c, 'L')
        self.rows = [row(102, ch=2), row(103)]       # 101 ended, a new one came
        self.assertIn('Nr 1 is no longer active', self.run_ft(c, 'I', '1'))

    def test_asks(self):
        c = self.cli()
        out = self.run_ft(c, 'Q')
        self.assertIn('MD2XYZ', out)
        self.assertIn('log.txt', out)
        self.assertIn('42 s', out)
        self.assertPlain(out)
        self.assertEqual(c._ft_cmds._ask_ids, [7])
        self.asks = []
        self.assertIn('No open questions', self.run_ft(c, 'Q'))

    def test_history(self):
        c = self.cli()
        out = self.run_ft(c, 'H')
        self.assertIn('MD3QRM', out)
        self.assertIn('refused: not accepted', out)
        self.assertPlain(out)
        self.hist = HIST * 50
        out = self.run_ft(c, 'H', '99')
        self.assertEqual(len([line for line in out.split('\r') if line]), ftc.HIST_MAX + 1)
        out = self.run_ft(c, 'H', '2')
        self.assertEqual(len([line for line in out.split('\r') if line]), 3)
        self.hist = []
        self.assertIn('No transfers yet', self.run_ft(c, 'H'))

    def test_hostile_peer_text_is_cleaned(self):
        self.rows = [row(1, call='MD1\x1b[2J', name='a\rb\x07c‮.png')]
        out = self.run_ft(self.cli())
        self.assertNotIn('\x1b', out)
        self.assertNotIn('\x07', out)
        self.assertNotIn('‮', out)
        self.assertEqual(len([line for line in out.split('\r') if line]), 2)

    def test_usage(self):
        c = self.cli()
        for words in (('X',), ('L', '1'), ('I',), ('Q', '1'), ('H', 'x'), ('H', '1', '2'), ('H', '\u00b2'),
                      ('H', '9' * 5000)):
            self.assertIn('FT [L] | I nr', self.run_ft(c, *words), words)

    def test_german(self):
        c = self.cli()
        c.set_cli_lang(0)
        self.rows = []
        self.assertIn('Keine laufenden', self.run_ft(c))


class TestControl(FtCase):
    def setUp(self):
        super().setUp()
        self.fts = {101: MagicMock(), 102: MagicMock()}
        p = patch.object(ftc.ft_status, 'find_ft', side_effect=lambda conns, key: self.fts.get(key))
        p.start()
        self.addCleanup(p.stop)
        self.c = self.cli()
        self.run_ft(self.c, 'L')

    def test_pause(self):
        out = self.run_ft(self.c, 'P', '1')
        self.assertIn('Nr 1: pause/resume requested', out)
        self.fts[101].request_pause.assert_called_once_with()
        self.rows[0]['can_pause'] = False
        self.assertIn('not possible in this state', self.run_ft(self.c, 'P', '1'))
        self.assertEqual(self.fts[101].request_pause.call_count, 1)

    def test_abort_needs_j(self):
        out = self.run_ft(self.c, 'A', '1')
        self.assertIn('Really abort Nr 1? Yes: FT A 1 J', out)
        self.assertIn('karte.png', out)
        self.assertPlain(out)
        self.assertIn('nothing changed', self.run_ft(self.c, 'A', '1', 'n'))
        self.fts[101].request_abort.assert_not_called()
        with self.assertLogs(ftc.logger, 'INFO') as logs:
            self.assertIn('Nr 1: abort requested', self.run_ft(self.c, 'A', '1', 'j'))
        self.assertIn("CLI MD1USR aborted TX 'karte.png'", logs.output[0])
        self.fts[101].request_abort.assert_called_once_with()
        self.assertIn('FT [L] | I nr', self.run_ft(self.c, 'A', '1', 'X'))

    def test_wait_tx_only_and_range(self):
        self.assertIn('Nr 1: send pause 30 s requested', self.run_ft(self.c, 'W', '1', '30'))
        self.fts[101].request_wait.assert_called_once_with(30)
        self.assertIn('send pause only when sending', self.run_ft(self.c, 'W', '2', '30'))
        for bad in ('361', '-1', 'x', '\u00b2', '9' * 5000):
            self.assertIn('0 to 360 s', self.run_ft(self.c, 'W', '1', bad))
        self.assertEqual(self.fts[101].request_wait.call_count, 1)
        self.fts[102].request_wait.assert_not_called()

    def test_stale_number_changes_nothing(self):
        self.rows = [row(102, ch=2, direction='RX')]
        for words in (('P', '1'), ('A', '1', 'J'), ('W', '1', '5')):
            self.assertIn('Nr 1 is no longer active', self.run_ft(self.c, *words))
        self.assertEqual(self.fts[101].method_calls, [])
        self.rows = [row(101)]
        del self.fts[101]                          # the row was read, then the transfer ended
        self.assertIn('Nr 1 is no longer active', self.run_ft(self.c, 'P', '1'))

    def test_without_login_nothing_is_changed(self):
        c = self.cli(right=False)
        c._ft_cmds._list_keys = [101]
        for words in (('P', '1'), ('A', '1', 'J'), ('W', '1', '5')):
            self.assertIn('file_sysop', self.run_ft(c, *words))
        self.assertEqual(self.fts[101].method_calls, [])


class TestAnswer(unittest.TestCase):
    """ real ft_ask: the question must still be open; M only on a direct connection; available() untouched """
    def setUp(self):
        ft_ask.clear()
        ft_ask.set_available(True)
        self.addCleanup(ft_ask.clear)
        self.addCleanup(ft_ask.set_available, False)
        p = patch.object(ft_ask, 'remember_call')
        self.remember = p.start()
        self.addCleanup(p.stop)
        self.direct = ft_ask.request('MD2XYZ', True, 'log.txt', 100, 'YAPP', ch_index=3)
        self.relayed = ft_ask.request('MD3ABC', False, 'b.bin', 100, 'YAPP', ch_index=4)
        c, _ = make_cli('NODE', sysop=True)
        c.rights_manager.is_cli_right.return_value = True
        self.c = c

    def run_ft(self, *words):
        return FtCase.run_ft(self.c, *words)

    def test_number_of_the_last_q_list(self):
        self.assertIn('run FT Q first', self.run_ft('J', '1'))
        self.run_ft('Q')
        self.assertIn('run FT Q first', self.run_ft('J', '3'))
        self.assertIsNone(self.direct.decision)

    def test_accept_and_refuse(self):
        self.run_ft('Q')
        self.assertIn('Question 1: accepted', self.run_ft('J', '1'))
        self.assertIs(self.direct.decision, True)
        self.assertIsNone(self.direct.remember)
        self.assertIn('Question 1 is no longer open', self.run_ft('N', '1'))
        self.assertIs(self.direct.decision, True)
        self.assertIn('Question 2: refused', self.run_ft('N', '2'))
        self.assertIs(self.relayed.decision, False)
        self.remember.assert_not_called()

    def test_m_remembers_only_direct_calls(self):
        self.run_ft('Q')
        self.assertIn('M only on a direct connection', self.run_ft('J', '2', 'M'))
        self.assertIsNone(self.relayed.decision)
        with self.assertLogs(ftc.logger, 'INFO') as logs:
            self.assertIn('call blocked for good', self.run_ft('N', '1', 'm'))
        self.assertTrue(any('CLI MD1USR answered' in line and 'call blocked' in line for line in logs.output))
        self.assertIs(self.direct.decision, False)
        self.assertEqual(self.direct.remember, 'deny')
        self.remember.assert_called_once_with('MD2XYZ', False)

    def test_bad_syntax(self):
        self.run_ft('Q')
        for words in (('J',), ('J', '1', 'X'), ('N', 'x')):
            out = self.run_ft(*words)
            self.assertTrue('FT [L] | I nr' in out or 'run FT Q first' in out, words)
        self.assertIsNone(self.direct.decision)

    def test_cli_does_not_count_as_front_end(self):
        before = ft_ask.available()
        self.run_ft('Q')
        self.run_ft('J', '1')
        self.assertEqual(ft_ask.available(), before)


if __name__ == '__main__':
    unittest.main()
