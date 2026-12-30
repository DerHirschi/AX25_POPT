"""KOORDINATION>GUI-2-160 (R82): facade area guestbook (cli/guestbook_ui_port) - the dialog 'Guestbook entries'.

  * contract (ui_port_area_check.AreaContract): names, docstrings, admin, local only, plain answers over the wire
  * guestbook.entries: newest first, in pages, also while the guestbook is off, no database = available False;
    the text one line without control characters
  * guestbook.delete: one / several / missing numbers, bad arguments refused, no database = JobFailed;
    ONE audit line per deletion (way, by, count, calls - never a text); nothing deleted = no line
  * over the net: viewer / operator refused for both (no deleting without admin); admin allowed (N172)
  * CLI GUEST DEL writes the same audit line (way cli)
Calls MD<n>xxx. Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import sqlite3
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from test_cli_guestbook import GbCase, GbSqlite
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

START = datetime(2026, 12, 24, 12, 0, 0)


class GbSqliteAnyThread(GbSqlite):
    """ slow queries run in the core's worker thread (the contract test): one connection for all threads """

    def __init__(self):
        self.con = sqlite3.connect(':memory:', check_same_thread=False)
        self.con.execute('CREATE TABLE cli_guestbook (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, '
                         'call TEXT NOT NULL, text TEXT NOT NULL)')


def filled(n=5, calls=('MD1ABC', 'MD2SPM')):
    """ n entries, numbers 1..n, the calls in turn (odd numbers calls[0]) """
    db = GbSqliteAnyThread()
    for i in range(n):
        db.gb_add(calls[i % len(calls)], f'Eintrag {i + 1}', START + timedelta(minutes=i), 1000)
    return db


def core_with(db):
    core = fake_core()
    core.get_database = lambda: db
    return core


class TestGuestbookUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'cli.guestbook_ui_port'
    AREA = 'guestbook'
    SAMPLE_ARGS = {'offset': 0, 'limit': 10, 'ids': [1]}

    def make_core(self):
        return core_with(filled())


class _Base(unittest.TestCase):
    def setUp(self):
        from cli import guestbook_ui_port as port
        self.port = port
        self.db = filled()
        self.core = core_with(self.db)
        self.sec = mock.Mock()
        patch = mock.patch('core.security.get_security', return_value=self.sec)
        patch.start()
        self.addCleanup(patch.stop)
        cfg = mock.patch('cli.cli_commands.cli_cmd_guestbook.guestbook_cfg',
                         return_value={'on': False, 'keep': 50, 'flood_interval_min': 10, 'flood_per_day': 5})
        cfg.start()
        self.addCleanup(cfg.stop)

    def entries(self, **args):
        return self.port._entries(self.core, **dict({'offset': 0, 'limit': 250}, **args))

    def delete(self, ids, who='MD9ADM (admin)', origin='local'):
        from core.ui_port.actor import running
        with running(who), mock.patch.object(self.port, 'current_origin', return_value=origin):
            return self.port._delete(self.core, ids=ids)

    def audits(self):
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('guestbook', 'entries_deleted')]


class TestEntries(_Base):
    def test_newest_first_also_while_off(self):
        res = self.entries()
        self.assertEqual((res['available'], res['on'], res['keep'], res['total']), (True, False, 50, 5))
        self.assertEqual([r[0] for r in res['rows']], [5, 4, 3, 2, 1])
        self.assertEqual(res['rows'][0][1:], ['2026-12-24 12:04:00', 'MD1ABC', 'Eintrag 5'])

    def test_pages(self):
        self.assertEqual([r[0] for r in self.entries(offset=2, limit=2)['rows']], [3, 2])
        self.assertEqual(self.entries(offset=5, limit=2)['rows'], [])
        for bad in ({'offset': -1}, {'limit': 0}, {'limit': 251}):
            with self.assertRaises(ValueError):
                self.entries(**bad)

    def test_text_one_line_no_control_characters(self):
        self.db.gb_add('MD3XSS', 'a\x1b[31mb\r\nc\x07 $ver {call} <b>x</b>', START + timedelta(hours=1), 1000)
        self.assertEqual(self.entries()['rows'][0][3], 'a [31mb c $ver {call} <b>x</b>')

    def test_no_database(self):
        self.core.get_database = lambda: None
        res = self.entries()
        self.assertEqual((res['available'], res['rows'], res['total']), (False, [], 0))


class TestDelete(_Base):
    def test_one_and_several_one_audit_line_each(self):
        self.assertEqual(self.delete([3]), {'deleted': [3], 'missing': []})
        self.assertEqual(self.delete([2, 5, 99]), {'deleted': [2, 5], 'missing': [99]})
        self.assertEqual(self.db.gb_total(), 2)
        lines = self.audits()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1].kwargs, {'by': 'MD9ADM (admin)', 'way': 'gui', 'count': 2, 'calls': 'MD1ABC MD2SPM'})
        self.assertNotIn('Eintrag', repr(self.sec.audit.call_args_list))           # never a text

    def test_net_way_and_nothing_deleted_no_line(self):
        self.delete([1], origin='net')
        self.assertEqual(self.audits()[-1].kwargs['way'], 'net')
        n = len(self.audits())
        self.assertEqual(self.delete([77]), {'deleted': [], 'missing': [77]})
        self.assertEqual(len(self.audits()), n)

    def test_bad_ids_refused(self):
        for bad in ([], ['1'], [0], [True], [1.0], list(range(1, 1002))):
            with self.assertRaises(ValueError):
                self.delete(bad)
        self.assertEqual(self.db.gb_total(), 5)

    def test_no_database(self):
        from core.ui_port.jobs import JobFailed
        self.core.get_database = lambda: None
        with self.assertRaises(JobFailed):
            self.delete([1])


class TestRoles(unittest.TestCase):
    def test_admin_local_only_net_admin_may_others_not(self):
        from cli import guestbook_ui_port  # noqa: F401  registers the names
        from core.ui_port import net_admin
        from core.ui_port.commands import COMMANDS, CommandRefused, check
        from core.ui_port.queries import QUERIES
        entries, delete = QUERIES['guestbook.entries'], COMMANDS['guestbook.delete']
        self.assertEqual((entries.role, delete.role), ('admin', 'admin'))
        self.assertTrue(entries.local_only and delete.local_only)
        for role in ('viewer', 'operator'):
            with self.assertRaises(CommandRefused):
                check('net', role, 'guestbook.delete', {'ids': [1]})
            self.assertNotEqual(net_admin.refusal(entries, 'net', role, {}), '')
        self.assertEqual(net_admin.refusal(delete, 'net', 'admin', {'ids': [1]}), '')
        self.assertEqual(net_admin.refusal(entries, 'net', 'admin', {'offset': 0, 'limit': 10}), '')


class TestCliDeleteAudit(GbCase):
    def test_guest_del_writes_the_line(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            c, sent = self.session()
            self.run_line(c, sent, b'SHOUT weg damit\r')
            s, ssent = self.session(call='MD2XYZ', sysop=True)
            self.assertIn(b'Deleted (nr 1)', self.run_line(s, ssent, b'GUEST DEL 1\r'))
            self.assertIn(b'No such entry', self.run_line(s, ssent, b'GUEST DEL 1\r'))
        lines = [c for c in sec.audit.call_args_list if c.args[:2] == ('guestbook', 'entries_deleted')]
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0].kwargs['way'], lines[0].kwargs['count'], lines[0].kwargs['calls']),
                         ('cli', 1, 'MD1ABC'))


del GbCase          # its own tests run in test_cli_guestbook

if __name__ == '__main__':
    unittest.main()
