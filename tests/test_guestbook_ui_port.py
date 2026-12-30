"""KOORDINATION>GUI-2-160 (R82): facade area guestbook (cli/guestbook_ui_port) - the dialog 'Guestbook entries'.

  * contract (ui_port_area_check.AreaContract): names, docstrings, admin, local only, plain answers over the wire
  * guestbook.entries: newest first, in pages, also while the guestbook is off, no database = available False;
    the text one line without control characters
  * guestbook.delete: one / several / missing numbers, bad arguments refused, no database = JobFailed;
    ONE audit line per deletion (gb_delete: way, by, count, calls - never a text); nothing deleted = no line
  * GUI-2-164: a database without pins (this fake) answers 5 values per row, pinned False, pinned 0; with DB-52's
    mixin (db_fixtures.make_memory_db): kept first, pin / unpin / 50 full, add under an own call (SHOUT filter, no
    flood limit, pinned at once), one audit line each (gb_pin / gb_unpin / gb_add)
  * over the net: viewer / operator refused for all four (nothing without admin); admin allowed (N172)
  (the CLI writes its own line per GUEST DEL / PIN / UNPIN: test_cli_guest_pin)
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
    SAMPLE_ARGS = {'offset': 0, 'limit': 10, 'ids': [1], 'on': True, 'call': 'MD1ABC', 'text': 'x',
                   'pinned': False}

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
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('guestbook', 'gb_delete')]


class TestEntries(_Base):
    def test_newest_first_also_while_off(self):
        res = self.entries()
        self.assertEqual((res['available'], res['on'], res['keep'], res['total']), (True, False, 50, 5))
        self.assertEqual([r[0] for r in res['rows']], [5, 4, 3, 2, 1])
        self.assertEqual(res['rows'][0][1:], ['2026-12-24 12:04:00', 'MD1ABC', 'Eintrag 5', False])
        self.assertEqual((res['pinned'], res['pin_max'], res['text_max']), (0, 50, 140))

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
        for bad in ([], ['1'], [0], [True], [1.0], list(range(1, 1052))):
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
        entries = QUERIES['guestbook.entries']
        cmds = {'guestbook.delete': {'ids': [1]}, 'guestbook.pin': {'ids': [1], 'on': True},
                'guestbook.add': {'call': 'MD1ABC', 'text': 'x', 'pinned': False}}
        self.assertEqual(entries.role, 'admin')
        self.assertTrue(entries.local_only)
        for name, args in cmds.items():
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)
            self.assertIn(name, net_admin.NOT_A_SETTER)
            for role in ('viewer', 'operator'):
                with self.assertRaises(CommandRefused):
                    check('net', role, name, args)
            self.assertEqual(net_admin.refusal(COMMANDS[name], 'net', 'admin', args), '', name)
        for role in ('viewer', 'operator'):
            self.assertNotEqual(net_admin.refusal(entries, 'net', role, {}), '')
        self.assertEqual(net_admin.refusal(entries, 'net', 'admin', {'offset': 0, 'limit': 10}), '')


def pin_db(n=6, calls=('MD1ABC', 'MD2SPM')):
    """ SQL_Database with DB-52's guestbook mixin (pins) on SQLite; n entries 1..n """
    from db_fixtures import make_memory_db
    db = make_memory_db(with_data=False)
    db.check_tables_exists('guestbook')
    for i in range(n):
        db.gb_add(calls[i % len(calls)], f'Eintrag {i + 1}', START + timedelta(minutes=i), 1000)
    return db


def has_pins() -> bool:
    try:
        return callable(getattr(pin_db(0), 'gb_pin', None))
    except Exception:       # noqa: BLE001  (no sqlite fixture)
        return False


OWN = ['MD1SYS', 'MD2SYS']


@unittest.skipUnless(has_pins(), 'needs gb_pin of DEV-DB (DB-52)')
class _PinBase(_Base):
    def setUp(self):
        super().setUp()
        self.db = pin_db()
        self.core = core_with(self.db)
        own = mock.patch('cli.guestbook_admin.own_calls', return_value=list(OWN))
        own.start()
        self.addCleanup(own.stop)

    def run_as(self, fnc, who='MD9ADM (admin)', origin='local', **args):
        from core.ui_port.actor import running
        with running(who), mock.patch.object(self.port, 'current_origin', return_value=origin):
            return fnc(self.core, **args)

    def pin(self, ids, on=True, **kw):
        return self.run_as(self.port._pin, ids=ids, on=on, **kw)

    def add(self, call='MD1SYS', text='Hallo', pinned=False, **kw):
        return self.run_as(self.port._add, call=call, text=text, pinned=pinned, **kw)

    def lines(self, action):
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('guestbook', action)]


class TestPin(_PinBase):
    def test_kept_first_then_newest(self):
        self.assertEqual(self.pin([2, 4]), {'done': [2, 4], 'missing': [], 'full': False})
        res = self.entries()
        self.assertEqual([(r[0], r[4]) for r in res['rows']], [(4, True), (2, True), (6, False), (5, False),
                                                                (3, False), (1, False)])
        self.assertEqual((res['pinned'], res['total']), (2, 6))
        self.assertEqual([r[0] for r in self.entries(offset=1, limit=2)['rows']], [2, 6])

    def test_one_audit_line_only_for_changes(self):
        self.pin([1, 2])
        self.pin([1, 3])                                    # 1 is kept already: only 3 changes
        self.pin([1, 99], on=False, origin='net')
        pins, unpins = self.lines('gb_pin'), self.lines('gb_unpin')
        self.assertEqual([c.kwargs['count'] for c in pins], [2, 1])
        self.assertEqual(pins[0].kwargs, {'by': 'MD9ADM (admin)', 'way': 'gui', 'count': 2, 'calls': 'MD1ABC MD2SPM'})
        self.assertEqual((unpins[0].kwargs['way'], unpins[0].kwargs['count']), ('net', 1))
        self.assertEqual(self.pin([1], on=False), {'done': [1], 'missing': [], 'full': False})   # no longer: no line
        self.assertEqual(len(self.lines('gb_unpin')), 1)
        self.assertNotIn('Eintrag', repr(self.sec.audit.call_args_list))

    def test_fifty_full(self):
        from cli.guestbook_admin import pin_max
        self.assertEqual(pin_max(), 50)
        for i in range(60):
            self.db.gb_add('MD3ABC', f'mehr {i}', START + timedelta(hours=1, minutes=i), 1000)
        ids = [r[0] for r in self.entries()['rows']][:51]
        res = self.pin(ids)
        self.assertEqual((len(res['done']), res['full']), (50, True))
        self.assertEqual(self.entries()['pinned'], 50)
        self.assertTrue(self.pin([ids[-1]])['full'])
        self.assertEqual(self.lines('gb_pin')[0].kwargs['count'], 50)

    def test_delete_takes_a_kept_one_too(self):
        self.pin([3])
        self.assertEqual(self.delete([3]), {'deleted': [3], 'missing': []})
        self.assertEqual(self.entries()['pinned'], 0)

    def test_bad_args(self):
        for bad in ([], [0], ['2'], [True]):
            with self.assertRaises(ValueError):
                self.pin(bad)
        from core.ui_port.jobs import JobFailed
        self.core.get_database = lambda: None
        with self.assertRaises(JobFailed):
            self.pin([1])


class TestAdd(_PinBase):
    def test_own_call_shout_filter_no_flood_limit(self):
        self.assertEqual(self.entries()['own_calls'], OWN)
        nrs = [self.add(text=f'Gruss {i}')['nr'] for i in range(8)]         # flood 10 min / 5 a day: not for the sysop
        self.assertTrue(all(nrs))
        nr = self.add(call='md2sys', text='  a\x1b[31mb\r\n  c  ')['nr']
        row = self.entries()['rows'][0]
        self.assertEqual((row[0], row[2], row[3], row[4]), (nr, 'MD2SYS', 'a [31mb c', False))
        self.assertEqual(len(self.lines('gb_add')), 9)
        self.assertEqual(self.lines('gb_add')[-1].kwargs, {'by': 'MD9ADM (admin)', 'way': 'gui', 'count': 1,
                                                          'calls': 'MD2SYS'})
        self.assertNotIn('Gruss', repr(self.sec.audit.call_args_list))

    def test_refusals_write_nothing(self):
        total = self.db.gb_total()
        for args, reason in (({'call': 'MD2SPM'}, 'call'), ({'call': ''}, 'call'), ({'text': ' \r\n '}, 'text'),
                             ({'text': 'x' * 141}, 'text')):
            self.assertEqual(self.add(**args), {'nr': None, 'reason': reason}, args)
        self.assertEqual(self.add(text='x' * 140)['reason'], '')
        self.assertEqual(self.db.gb_total(), total + 1)
        with self.assertRaises(ValueError):
            self.add(text='x' * 5000)
        self.assertEqual(len(self.lines('gb_add')), 1)

    def test_full_and_db_apart(self):
        # CORE>GUI-2-15: 'full' only when 50 are kept; another ValueError of gb_add is 'db'; no pins: 'db'
        with mock.patch.object(self.db, 'gb_add', side_effect=ValueError('other')):
            self.assertEqual(self.add(pinned=True), {'nr': None, 'reason': 'db'})
            self.assertEqual(self.add(), {'nr': None, 'reason': 'db'})
        plain = filled(1)                                   # a database without pins
        self.core.get_database = lambda: plain
        self.assertEqual(self.add(pinned=True), {'nr': None, 'reason': 'db'})
        self.assertTrue(self.add()['nr'])
        with self.assertRaises(TypeError):                  # a real program error is not hidden
            with mock.patch.object(plain, 'gb_add', side_effect=TypeError('bug')):
                self.add()

    def test_kept_at_once_and_full(self):
        res = self.add(pinned=True)
        self.assertTrue(res['nr'])
        self.assertEqual(self.entries()['rows'][0][::4], [res['nr'], True])
        with mock.patch('sql_db.db_guestbook.GB_PIN_MAX', 1):
            self.assertEqual(self.add(text='noch einer', pinned=True), {'nr': None, 'reason': 'full'})
        self.assertEqual(len(self.lines('gb_add')), 1)



class TestAuditOfAdd(unittest.TestCase):
    """ KOORDINATION>GUI-2-172: 'pinned' (keep the entry) is a switch whose name holds 'pin' - the net audit names
        it as True / False, never another value (AUDIT_REDACT + AUDIT_SWITCH, read by DEV-Security) """

    def test_bool_kept_text_hidden(self):
        from core.ui_port import commands, leaks
        self.assertEqual(commands.AUDIT_SWITCH, {'guestbook.add': ('pinned',)},
                         'AUDIT_SWITCH: each new entry needs a reading of DEV-Security (KOORDINATION>GUI-2-172)')
        for value in (True, False):
            out = commands._audit_args('guestbook.add', {'call': 'MD2AAA', 'text': 'Hallo', 'pinned': value})
            self.assertIs(out['pinned'], value)
        out = commands._audit_args('guestbook.add', {'call': 'MD2AAA', 'text': 'Hallo', 'pinned': 'TwSecret9Q'})
        self.assertEqual(out['pinned'], leaks.REDACTED)
        for odd in (1, 0, None, 'True'):
            self.assertEqual(commands._audit_args('guestbook.add', {'pinned': odd})['pinned'], leaks.REDACTED)

    def test_text_never_only_its_length(self):
        """ SECURITY>GUI-2-33 SOLL: the net_command audit keeps the length of the entry's text, never the text """
        from core.ui_port import commands, leaks
        text = 'Vy 73 TwSecret9Q \x1b[31m' + 'x' * 4000
        out = commands._audit_args('guestbook.add', {'call': 'MD2AAA', 'text': text, 'pinned': True})
        self.assertEqual(out, {'call': 'MD2AAA', 'text': leaks.REDACTED, 'text_len': len(text), 'pinned': True})
        self.assertNotIn('TwSecret9Q', repr(out))


class TestOwnCalls(unittest.TestCase):
    def test_own_calls_are_the_base_calls(self):
        from cli import guestbook_admin
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', return_value=['MD2SYS-3', 'md1sys', 'MD2SYS', '']):
            self.assertEqual(guestbook_admin.own_calls(), ['MD1SYS', 'MD2SYS'])


del GbCase          # its own tests run in test_cli_guestbook

if __name__ == '__main__':
    unittest.main()
