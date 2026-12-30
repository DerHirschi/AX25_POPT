"""R75 TW-P147-2 (KOORDINATION>USERDB-85): the User-DB facade answers in pages bounded in bytes. userdb.overview_page
and userdb.calls_page give {rows|calls, next, total} below PAGE_BYTES (< 192 KiB, a wire message holds 256 KiB);
userdb.overview / calls refuse more than one page, map_points cuts its points. The window loads all pages, locally
and over the line. x1/x10/x20/x50 of 1500 entries in live form; invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import threading
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from UserDB import userdb_ui_port as up
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import wire
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import QUERIES

BASE = 1500
FACTORS = (1, 10, 20, 50)
T0 = datetime(2026, 12, 1, 8, 0, 0)
LIMIT = 192 * 1024


def _call(i):
    a, b, c = (i // 676) % 26, (i // 26) % 26, i % 26
    return 'MD%d%s%s%s' % (i // 17576 % 10, chr(65 + a), chr(65 + b), chr(65 + c))


def userdb(n):
    from UserDB.UserDBmain import UserDB
    db = UserDB()
    typs = ('SYSOP', 'NODE', 'BBS', 'USER', 'DIGI')
    for i in range(n):
        ent = db.get_entry(_call(i), add_new=True)
        ent.Name, ent.TYP = 'Name%d' % (i % 97), typs[i % len(typs)]
        ent.LOC, ent.QTH, ent.Land = 'JO40AB', 'Musterstadt an der Musterau', 'Deutschland'
        ent.Lat, ent.Lon, ent.Distance = 50.0 + (i % 1000) / 1000.0, 8.0 + (i % 777) / 1000.0, 10.0 + i % 900
        ent.Sysop_Call = _call(i + 1) if i % 3 else ''
        ent.last_conn = T0 - timedelta(minutes=i)
    return db


def ask(core, name, **kw):
    q = QUERIES[name]
    args = {k: spec[1] for k, spec in q.args.items() if isinstance(spec, tuple)}
    args.update(kw)
    return q.fnc(core, **args)


def size(value):
    return len(wire.dumps({'ok': True, 'value': value}).encode('utf-8'))


def all_pages(core, name, key, **kw):
    out, start, sizes = [], 0, []
    while True:
        got = ask(core, name, start=start, **kw)
        sizes.append(size(got))
        out += got[key]
        if got['next'] == -1:
            return out, sizes, got['total']
        assert got['next'] > start
        start = got['next']


class Page(unittest.TestCase):
    def test_page_bounds(self):
        items = ['x' * 100] * 50
        page, nxt = up._page(items, 0, budget=1000)
        self.assertEqual((len(page), nxt), (9, 9))           # 103 bytes each (quotes, comma)
        self.assertEqual(up._page(items, 45, budget=1000), (items[45:], -1))
        self.assertEqual(up._page(['y' * 5000], 0, budget=1000), (['y' * 5000], -1), 'at least one')
        self.assertEqual(up._page([], 0), ([], -1))
        with self.assertRaises(ValueError):
            up._page(items, -1)


class Sizes(TmpDataDirMixin, unittest.TestCase):
    def test_pages_x1_to_x50(self):
        for factor in FACTORS:
            db = userdb(BASE * factor)
            core = SimpleNamespace(get_userDB=lambda: db, get_aprs_ais=lambda: None)
            with self.subTest(factor=factor):
                t = time.monotonic()
                rows, sizes, total = all_pages(core, 'userdb.overview_page', 'rows', sort='call')
                self.assertEqual(len(rows), total)
                self.assertEqual(rows, up._overview_rows(core, 'call', False), 'all pages = the whole list, in order')
                self.assertLess(max(sizes), LIMIT)
                calls, csizes, ctotal = all_pages(core, 'userdb.calls_page', 'calls')
                self.assertEqual(calls, up._all_calls(core, ''))
                self.assertLess(max(csizes), LIMIT)
                points = ask(core, 'userdb.map_points', limit=up.MAP_LIMIT_MAX)
                self.assertLess(size(points), LIMIT)
                self.assertEqual(len(points['points']) + points['cut'], min(points['total'], up.MAP_LIMIT_MAX))
                one = []
                for start in (0, len(rows) // 2):
                    t1 = time.monotonic()
                    ask(core, 'userdb.overview_page', sort='call', start=start)
                    one.append(time.monotonic() - t1)
                if factor <= 20:     # a job query answers within JOB_WAIT_S (0.5 s); x50: printed only
                    self.assertLess(max(one), 0.5, 'one page in the time of a job query')
                print('P147-2 x%d page %.3f s' % (factor, max(one)))
                print('P147-2 x%d: %d rows in %d pages, %.2f s' % (factor, len(rows), len(sizes),
                                                                time.monotonic() - t))
                if factor == 1:
                    self.assertEqual(len(ask(core, 'userdb.overview')), total, 'x1 fits one answer as before')
                    self.assertEqual(points['cut'], 0)
                else:
                    with self.assertRaises(JobFailed) as cm:
                        ask(core, 'userdb.overview')
                    self.assertIn('userdb.overview_page', str(cm.exception))
                if factor >= 20:
                    with self.assertRaises(JobFailed):
                        ask(core, 'userdb.calls')

    def test_bad_start(self):
        db = userdb(10)
        core = SimpleNamespace(get_userDB=lambda: db)
        with self.assertRaises(ValueError):
            ask(core, 'userdb.overview_page', start=-1)
        got = ask(core, 'userdb.overview_page', start=999)
        self.assertEqual((got['rows'], got['next']), ([], -1))


class Window(unittest.TestCase):
    """ gui/UserDB/userdb_access: the window loads every page """

    def test_pages_loop(self):
        from gui.UserDB import userdb_access as ua
        asked = []

        def fake(owner, name, **args):
            asked.append((name, args.get('start')))
            data = list(range(25))
            start = args['start']
            page = data[start:start + 10]
            nxt = start + 10 if start + 10 < len(data) else -1
            return {'calls': page, 'rows': [[x] for x in page], 'next': nxt, 'total': len(data)}
        orig = ua._query
        ua._query = fake
        try:
            self.assertEqual(ua.UserDbAccess(None).keys(), list(range(25)))
            self.assertEqual(asked, [('userdb.calls_page', 0), ('userdb.calls_page', 10), ('userdb.calls_page', 20)])
            self.assertEqual(len(ua.UserDbAccess(None).overview('call', False)), 25)
            ua._query = lambda owner, name, **a: {'calls': [1], 'next': a['start']}      # a stuck core
            self.assertEqual(ua.UserDbAccess(None).keys(), [1])
            ua._query = lambda owner, name, **a: None                                       # not answered
            self.assertEqual(ua.UserDbAccess(None).keys(), [])
        finally:
            ua._query = orig


class OverTheLine(TmpDataDirMixin, unittest.TestCase):
    """ real GuiListener over loopback, an admin (harness of test_gui_listener_loopback_r66): x10 overview in pages """

    def setUp(self):
        TmpDataDirMixin.setUp(self)
        from test_gui_listener_loopback_r66 import Env
        from test_gui_net_api_r66 import PW
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.env.acc.users['MD4ADM'] = ['admin', PW, 'h-admin', False]
        self.pw = PW
        self.db = userdb(BASE * 10)
        self.env.core.get_userDB = lambda: self.db

    def client(self):
        from core.ui_port.net.client import NetClient
        from test_gui_listener_loopback_r66 import LOCAL
        c = NetClient(LOCAL, self.env.port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async('MD4ADM', self.pw, lambda ok, error, info: got.append((ok, error)))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.assertTrue(got and got[0][0], got)
        return c

    def off_main(self, fn, *args, **kwargs):
        """ USERDB-140 (win VM 4 of 5 red: 'transfer broken: too many requests'): the parts of a large page cost the
            client's rate (PRIO 168 SOLL 1); only off the GUI thread does the client wait retry_s on a 429 - the
            remote GUI asks from its job thread, so the test does too (the brake stays real) """
        out = {}

        def run():
            try:
                out['value'] = fn(*args, **kwargs)
            except BaseException as ex:     # noqa: BLE001 - raised again in the test thread
                out['error'] = ex
        worker = threading.Thread(target=run, name='p147-query', daemon=True)
        worker.start()
        worker.join(60)
        self.assertFalse(worker.is_alive(), 'query hangs')
        if 'error' in out:
            raise out['error']
        return out['value']

    def test_x10_overview_in_pages(self):
        c = self.client()
        rows, start, pages = [], 0, 0
        while True:
            got = self.off_main(c.query, 'userdb.overview_page', sort='call', start=start)
            rows += got['rows']
            pages += 1
            if got['next'] == -1:
                break
            start = got['next']
        self.assertEqual(len(rows), got['total'])
        self.assertGreaterEqual(len(rows), BASE * 10)
        self.assertGreater(pages, 1)
        self.assertEqual(c.state, 'connected')
        with self.assertRaises(Exception):
            c.query('userdb.overview', sort='call')         # refused cleanly, the line stays
        self.assertEqual(c.state, 'connected')
        got = self.off_main(c.query, 'userdb.map_points', limit=up.MAP_LIMIT_MAX)
        self.assertGreater(len(got['points']), 0)
        self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
