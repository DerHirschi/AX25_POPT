"""
Testwache PRIO 147, part User-DB: userdb.overview (the whole overview list in one answer), userdb.calls,
userdb.map_points (window default and the highest limit), userdb.prmail_all. Blind as part MH: a network answer fits
into wire.MAX_TEXT_BYTES or is a clean refusal; over the real listener the overview of the window arrives at x1 and
the client stays connected; locally complete at x50 with times. Calls MD<n>xxx.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace

import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
import UserDB.userdb_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port.jobs import JobFailed
from gui.UserDB import overview_model as om
from test_tw_load_mh_p147 import LIMIT, _Net, ask, note

PAGES = (('userdb.overview', dict(sort='call')), ('userdb.calls', {}),
         ('userdb.map_points', dict(limit=om.MAP_MAX_DEFAULT)), ('userdb.map_points', dict(limit=om.MAP_MAX_LIMITS[1])),
         ('userdb.prmail_all', {}))


class Sizes(TmpDataDirMixin, unittest.TestCase):
    def test_every_answer_fits_a_wire_message_or_is_refused(self):
        for factor in bl.FACTORS:
            n = bl.BASE['userdb'] * factor
            db = bl.userdb(n)
            core = SimpleNamespace(get_userDB=lambda: db, get_aprs_ais=lambda: bl.AisStub())
            for name, kw in PAGES:
                with self.subTest(factor=factor, name=name, **kw):
                    try:
                        value, dt = bl.timed(lambda: ask(core, name, **kw))
                    except JobFailed as ex:
                        self.assertTrue(str(ex))
                        note(name, kw, f'x{factor}', 'refused', ex)
                        continue
                    size = bl.wire_size(value)
                    note(name, kw, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
                    self.assertLessEqual(size, LIMIT, f'{name} {kw} x{factor}: {size} bytes > wire.MAX_TEXT_BYTES')
                    if name == 'userdb.overview':
                        self.assertGreaterEqual(len(value), n, 'locally complete (plus the entries UserDB makes itself)')


class OverTheLine(TmpDataDirMixin, _Net):
    def setUp(self):
        TmpDataDirMixin.setUp(self)
        _Net.setUp(self)
        self.db = bl.userdb(bl.BASE['userdb'] * bl.NET_FACTOR)
        self.env.core.get_userDB = lambda: self.db

    def test_overview_arrives_and_client_stays(self):
        """ R76 (TW-P147-7): the overview window reads userdb.overview_page page by page; the whole
        userdb.overview may be refused clearly, the client stays connected """
        c = self.client()
        try:
            c.query('userdb.overview', sort='call')
        except Exception as ex:     # noqa: BLE001
            note('userdb.overview', 'over the line', ex)
            self.assertEqual(c.state, 'connected', ex)
        rows, start = [], 0
        for _ in range(1000):
            try:
                got = c.query('userdb.overview_page', sort='call', reverse=False, start=start, lead=False)
            except Exception as ex:     # noqa: BLE001
                self.fail(f'userdb.overview_page at {start} x{bl.NET_FACTOR} over the line: {type(ex).__name__}: {ex} '
                          f'(client {c.state})')
            rows.extend(got.get('rows') or [])
            nxt = got.get('next')
            if not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= start:
                break
            start = nxt
        self.assertGreaterEqual(len(rows), bl.BASE['userdb'] * bl.NET_FACTOR)
        self.assertEqual(c.state, 'connected')

    def test_map_points_default_arrives(self):
        c = self.client()
        got = c.query('userdb.map_points', limit=om.MAP_MAX_DEFAULT)
        self.assertEqual(len(got['points']), min(om.MAP_MAX_DEFAULT, bl.BASE['userdb'] * bl.NET_FACTOR))
        self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
