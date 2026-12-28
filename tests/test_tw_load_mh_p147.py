"""
Testwache PRIO 147 (load tests with live forms blown up x1/x10/x20/x50), part MH: mh.list, mh.axip, mh.paths,
mh.by_port. Blind against the order (P147_auftrag.md) and the facade's own rules: a network answer is wire data of at
most wire.MAX_TEXT_BYTES (256 KiB), else the client cannot read it; what goes over the line is complete or a clean,
logged refusal with a hint - never a lost connection or a silently empty window (P131).
- Sizes: every page the remote GUI asks (FacadeMH: limit LIST_MAX) at x1..x50 fits into a wire message, or the core
  refuses it with an error text.
- Over the line (real GuiListener + NetClient, loopback, admin): the MH page of the facade at x NET_FACTOR arrives, the client
  stays connected; FacadeMH over NetClient gets every row (the remote MH window).
- Locally the answer is complete at x50, and the times are measured (printed, bound generous).
Calls MD<n>xxx, RFC 5737, 127.0.0.1.
"""
import cli  # noqa: F401
import sys
import time
import unittest
from types import SimpleNamespace

import tw_bloat_p147 as bl
from core.ui_port import QUERIES, wire
from core.ui_port.jobs import JobFailed
import ax25.ax25_util.mh_ui_port as mp
from gui.guiMH import mh_facade as fm

LIMIT = wire.MAX_TEXT_BYTES


def ask(core, name, **kw):
    q = QUERIES[name]
    args = {}
    for k, spec in q.args.items():
        if isinstance(spec, tuple):
            args[k] = spec[1]
    args.update(kw)
    return q.fnc(core, **args)


def note(*a):
    print('P147', *a, file=sys.stderr)


# the pages as the remote GUI asks them
PAGES = (('mh.list', dict(limit=fm.LIST_MAX)), ('mh.axip', {}), ('mh.paths', dict(limit=fm.LIST_MAX)),
         ('mh.by_port', dict(port_id=1, limit=fm.LIST_MAX)))


class Sizes(unittest.TestCase):
    def test_every_page_fits_a_wire_message_or_is_refused(self):
        for factor in bl.FACTORS:
            core = SimpleNamespace()
            bl.attach_mh(core, bl.BASE['mh'] * factor)
            for name, kw in PAGES:
                with self.subTest(factor=factor, name=name):
                    try:
                        value, dt = bl.timed(lambda: ask(core, name, **kw))
                    except JobFailed as ex:
                        self.assertTrue(str(ex), 'a refusal says why')
                        note(name, f'x{factor}', 'refused', ex)
                        continue
                    size = bl.wire_size(value)
                    note(name, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
                    self.assertLessEqual(size, LIMIT, f'{name} x{factor}: {size} bytes > wire.MAX_TEXT_BYTES')

    def test_local_answer_complete_at_x50(self):
        core = SimpleNamespace()
        n = bl.BASE['mh'] * 50
        bl.attach_mh(core, n)
        seen, offset = set(), 0
        t = time.perf_counter()
        while True:
            page = ask(core, 'mh.list', offset=offset, limit=mp.LIST_MAX)
            seen.update((r['port_id'], r['call']) for r in page['rows'])
            offset += len(page['rows'])
            if not page['rows'] or offset >= page['total']:
                break
        dt = time.perf_counter() - t
        note('mh.list all pages', f'x50 ({n})', f'{dt:.2f} s')
        self.assertEqual(len(seen), n)
        self.assertLess(dt, 120)


class _Net(unittest.TestCase):
    """ real GuiListener over loopback (harness of test_gui_listener_loopback_r66), an admin """
    def setUp(self):
        from test_gui_listener_loopback_r66 import Env
        from test_gui_net_api_r66 import PW
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.env.acc.users['MD4ADM'] = ['admin', PW, 'h-admin', False]
        self.pw = PW
        self.mh = bl.attach_mh(self.env.core, bl.BASE['mh'] * bl.NET_FACTOR)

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


class OverTheLine(_Net):
    def check_page(self, c, page, offset, limit):
        """ the page contract since TW-P147-1 (DEV-Core 8470e313a): at most limit rows, cut by bytes, next = the
            offset of the following page (None at the end), the connection stays """
        self.assertEqual(c.state, 'connected')
        self.assertEqual(page['offset'], offset)
        self.assertTrue(0 < len(page['rows']) <= limit, len(page['rows']))
        end = offset + len(page['rows'])
        self.assertIn('next', page, 'a page names the offset of the following one')
        self.assertEqual(page['next'], end if end < page['total'] else None)

    def read_all(self, c, limit):
        """ all pages from offset 0 on, by next: [rows], pages """
        rows, offset, pages = [], 0, 0
        while offset is not None:
            try:
                page = c.query('mh.list', offset=offset, limit=limit)
            except Exception as ex:     # noqa: BLE001
                self.fail(f'mh.list offset={offset} limit={limit} at x{bl.NET_FACTOR} over the line: '
                          f'{type(ex).__name__}: {ex} (client {c.state})')
            self.check_page(c, page, offset, limit)
            rows += page['rows']
            offset = page['next']
            pages += 1
            self.assertLess(pages, 1000, 'pages do not end')
        return rows, pages

    def test_facade_page_arrives_and_client_stays(self):
        """ limit 1000 at x20 (2240 stations, ~322 KB a page before): every page arrives, together all rows,
            each station once """
        c = self.client()
        rows, pages = self.read_all(c, fm.LIST_MAX)
        n = bl.BASE['mh'] * bl.NET_FACTOR
        calls = [(r['call'], r['port_id']) for r in rows]
        note('mh.list pages', f'limit {fm.LIST_MAX}', f'x{bl.NET_FACTOR}', f'{pages} pages', f'{len(rows)} rows')
        self.assertEqual(len(rows), n)
        self.assertEqual(len(set(calls)), n, 'a station twice')
        self.assertEqual(c.state, 'connected')

    def test_smaller_page_arrives(self):
        """ counter-check: the same list in pages of 500 goes through, the same rows """
        c = self.client()
        rows, _pages = self.read_all(c, 500)
        self.assertEqual(len(rows), bl.BASE['mh'] * bl.NET_FACTOR)
        self.assertEqual(c.state, 'connected')

    def test_remote_mh_window_gets_every_row(self):
        c = self.client()
        facade = fm.FacadeMH(c)
        ents = list(facade.get_sort_mh_entry('last', False).values())
        n = bl.BASE['mh'] * bl.NET_FACTOR
        self.assertEqual(len(ents), min(n, fm.ROWS_MAX), f'remote MH window: {len(ents)} of {n} rows')


if __name__ == '__main__':
    unittest.main()
