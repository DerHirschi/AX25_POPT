""" KOORDINATION>BBS-277 (user): GUEST PIN <nr> / GUEST UNPIN <nr> keep a guestbook entry for good (DB-52 gb_pin), in
the node and in the box, like GUEST DEL only for the sysop after SYS; GUEST marks a kept entry with '*' after the
number; one audit line per DEL / PIN / UNPIN with number and call, never the text; $shout stays the newest 3. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from cfg.popt_config import POPT_CFG
from cli import StringVARS as sv
from cli.cli_commands import cli_cmd_guestbook as gb
from cli_fake import make_cli
from db_fixtures import make_memory_db

HAS_PIN = callable(getattr(make_memory_db(with_data=False), 'gb_pin', None))
CFG_ON = {'on': True, 'flood_interval_min': 0, 'flood_per_day': 0, 'keep': 3}


@unittest.skipUnless(HAS_PIN, 'needs gb_pin of DEV-DB (DB-52)')
class PinCase(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('guestbook')
        gb.GB_LOG_THROTTLE.reset()
        patcher = patch.object(POPT_CFG, 'get_guestbook_cfg', create=True, side_effect=lambda: dict(CFG_ON))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.audit = MagicMock()
        patcher = patch('core.security.get_security', return_value=MagicMock(audit=self.audit))
        patcher.start()
        self.addCleanup(patcher.stop)

    def session(self, typ, sysop=True, call='MD1SYS'):
        c, sent = make_cli(typ, sysop=sysop, call=call)
        c._connection.fixed_rights_level = ''
        c._guestbook_cmds._popt_handler = MagicMock(get_database=MagicMock(return_value=self.db))
        c.change_cli_state(0)
        c.cli_exec(b'')
        sent.clear()
        return c, sent

    @staticmethod
    def run_line(c, sent, line: bytes) -> str:
        sent.clear()
        c.cli_exec(line)
        return b''.join(sent).decode('utf-8', 'replace')

    def add(self, call, text, minute):
        return self.db.gb_add(call, text, datetime(2026, 12, 30, 10, minute), CFG_ON['keep'])


class TestPin(PinCase):
    def test_pin_keeps_the_entry_and_marks_it(self):
        for typ in ('NODE', 'BOX'):
            with self.subTest(cli=typ):
                self.setUp()
                first = self.add('MD2ABC', 'bleibt', 0)
                c, sent = self.session(typ)
                self.assertIn(f'Kept (nr {first})', self.run_line(c, sent, f'GUEST PIN {first}\r'.encode()))
                for i in range(1, 6):
                    self.add('MD3ABC', f'neu {i}', i)                     # keep 3: the pinned one stays
                out = self.run_line(c, sent, b'GUEST 10\r')
                lines = [ln for ln in out.split('\r') if 'MD2ABC' in ln]
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith(f' {first:>4}*'), lines[0])
                self.assertNotIn('*', ''.join(ln[:6] for ln in out.split('\r') if 'MD3ABC' in ln))
                self.audit.assert_called_with('guestbook', 'gb_pin', call='MD1SYS', nr=first)
                self.assertIn(f'No longer kept (nr {first})',
                              self.run_line(c, sent, f'GUEST UNPIN {first}\r'.encode()))
                self.audit.assert_called_with('guestbook', 'gb_unpin', call='MD1SYS', nr=first)

    def test_only_the_sysop_after_sys(self):
        first = self.add('MD2ABC', 'bleibt', 0)
        for typ in ('NODE', 'BOX'):
            c, sent = self.session(typ, sysop=False, call='MD4USR')
            for cmd in ('PIN', 'UNPIN', 'DEL'):
                with self.subTest(cli=typ, cmd=cmd):
                    self.assertIn('Sysop login (SYS) required',
                                  self.run_line(c, sent, f'GUEST {cmd} {first}\r'.encode()))
        self.audit.assert_not_called()
        self.assertEqual([r[4] for r in self.db.gb_list_ex(5)], [False])

    def test_wrong_number_and_syntax(self):
        c, sent = self.session('BOX')
        self.assertIn('Not possible', self.run_line(c, sent, b'GUEST PIN 999\r'))
        self.assertIn('No such entry', self.run_line(c, sent, b'GUEST UNPIN 999\r'))
        self.assertIn('GUEST PIN <nr>', self.run_line(c, sent, b'GUEST PIN x\r'))
        self.assertIn('GUEST UNPIN <nr>', self.run_line(c, sent, b'GUEST UNPIN\r'))
        self.audit.assert_not_called()

    def test_delete_has_an_audit_line_without_text(self):
        first = self.add('MD2ABC', 'geheimer Text', 0)
        c, sent = self.session('NODE')
        self.assertIn(f'Deleted (nr {first})', self.run_line(c, sent, f'GUEST DEL {first}\r'.encode()))
        self.audit.assert_called_once_with('guestbook', 'gb_delete', call='MD1SYS', nr=first)
        self.assertNotIn('geheim', repr(self.audit.call_args))

    def test_shout_stays_the_newest_three(self):
        first = self.add('MD2ABC', 'alt und gepinnt', 0)
        self.db.gb_pin(first, True)
        for i in range(1, 4):
            self.add('MD3ABC', f'neu {i}', i)
        out = sv.get_shout(port_handler=MagicMock(get_database=MagicMock(return_value=self.db)))
        self.assertEqual(out.split('\n'), ['30.12. 10:03 MD3ABC: neu 3', '30.12. 10:02 MD3ABC: neu 2',
                                           '30.12. 10:01 MD3ABC: neu 1'])

    def test_database_without_pins(self):
        db = MagicMock(spec=['gb_add', 'gb_list', 'gb_total', 'gb_count', 'gb_delete'])
        db.gb_list.return_value = [(1, datetime(2026, 12, 30, 10, 0), 'MD2ABC', 'alt')]
        db.gb_total.return_value = 1
        c, sent = self.session('BOX')
        c._guestbook_cmds._popt_handler.get_database.return_value = db
        self.assertIn('Not available', self.run_line(c, sent, b'GUEST PIN 1\r'))
        out = self.run_line(c, sent, b'GUEST\r')
        self.assertIn('   1 30.12. 10:00 MD2ABC', out)                    # listed, no mark


if __name__ == '__main__':
    unittest.main()
