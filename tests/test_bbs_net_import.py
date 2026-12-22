""" PRIO 58c rest: old mails read once from pms_in_msg.path (bbs_in_paths_page) and the monthly local PN to the
    sysop with the partner suggestions. Invented calls (MD<n>xxx) only. """
import threading
import time
import unittest
from unittest import mock

from bbs import bbs_net_data as nd
from test_bbs_net_data import FakeDB, MAIL, OWN, orows, r, ts

CUTOFF_TS = ts(2026, 12, 20, 12)


def local(epoch):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(epoch))


def old_row(msgid, rx_epoch, lines=MAIL, typ='B'):
    return (msgid, str(list(lines)), local(rx_epoch), typ)


class DB(FakeDB):
    """ FakeDB plus the 58c hint table, pms_in_msg pages and prune """
    def __init__(self, mails=()):
        super().__init__()
        self.db = True
        self.hints = {}
        self.mails = list(mails)
        self.pages = 0

    def bbs_net_hint_get(self, kind, subject):
        h = self.hints.get((kind, subject))
        return dict(h, kind=kind, subject=subject) if h else None

    def bbs_net_hint_set(self, kind, subject, state, until_ts=None, text=None, now=None):
        self.hints[(kind, subject)] = dict(state=state, until_ts=until_ts, last_text=text)
        return True

    def bbs_net_hints(self):
        return [dict(kind=k[0], subject=k[1], **v) for k, v in self.hints.items()]

    def bbs_net_nodes(self):
        return [dict(callsign='MD5BBS', address='MD5BBS.#QQQ.ABC.NLD.EU')]

    def bbs_in_paths_page(self, after_msgid=0, limit=500):
        self.pages += 1
        return [m for m in self.mails if m[0] > after_msgid][:limit]

    def bbs_net_prune(self, before):
        return {}


def box(db, sysop='MD7SYP'):
    from bbs.bbs_main import BBS
    b = object.__new__(BBS)
    b._logTag = 'test: '
    b._pms_cfg = dict(user=OWN, sysop=sysop)
    b._fwd_cfg = {'MD3BBS': {}}
    b._fwd_BBS_q = {}
    b._db = db
    b._net = nd.NetDayStore(OWN)
    b._net_lock = threading.Lock()
    b._net_flush_next = 0
    b._net_prune_day = ''
    b._port_handler = mock.Mock(spec=['get_routing_engine', 'get_MH'])
    b._port_handler.get_routing_engine.return_value = None
    mh = mock.Mock()
    mh.mh_get_data_fm_call.side_effect = lambda c: c == 'MD5BBS'
    b._port_handler.get_MH.return_value = mh
    b._mb_rx_sender_known = lambda call: False
    b.queue_system_pn = mock.Mock(return_value=True)
    return b


def run_import(b, now, turns=50):
    for _ in range(turns):
        if getattr(b, '_net_import_state', None) == 'done':
            return
        b._net_import_step(b._db, now)


class TestColumn(unittest.TestCase):
    def test_path_column_without_eval(self):
        col = str(MAIL)
        self.assertEqual(nd.path_lines_from_column(col), MAIL)
        self.assertEqual(nd.path_lines_from_column(col.encode()), MAIL)
        self.assertEqual(nd.path_lines_from_column('[]'), [])
        self.assertEqual(nd.path_lines_from_column("__import__('os').system('x')"), [])
        cut = col[:col.index(MAIL[2]) + 12]                    # VARCHAR cut inside the third stamp
        self.assertEqual(len(nd.hops_from_lines(nd.path_lines_from_column(cut))), 2)

    def test_local_time(self):
        self.assertEqual(nd.local_sql_ts(local(RX_A)), RX_A)
        for bad in ('', None, 'gestern', b'2026-13-01 00:00:00'):
            self.assertIsNone(nd.local_sql_ts(bad))


RX_A = ts(2026, 12, 18, 10, 30)
RX_B = ts(2026, 12, 19, 10, 30)
RX_LIVE = ts(2026, 12, 20, 10, 30)


class TestImport(unittest.TestCase):

    def test_reads_old_days_only_once(self):
        db = DB([old_row(1, RX_A), old_row(2, RX_A), old_row(3, RX_B), old_row(4, RX_LIVE), old_row(5, RX_B, [])])
        db.origins[(nd.utc_day(RX_LIVE), 'MD5BBS', 'MD3BBS')] = dict(day=nd.utc_day(RX_LIVE), origin_call='MD5BBS',
                                                                     via_call='MD3BBS', n=1)     # counted live
        b = box(db)
        b.NET_IMPORT_PAGE = 2
        run_import(b, CUTOFF_TS)
        self.assertEqual(b._net_import_state, 'done')
        self.assertEqual(db.hints[('import', 'paths')]['state'], 'done')
        self.assertEqual(db.edges[(nd.utc_day(RX_A), 'MD3BBS', OWN)]['n'], 2, 'counts go on across pages')
        self.assertEqual(db.edges[(nd.utc_day(RX_B), 'MD3BBS', OWN)]['n'], 1)
        self.assertEqual(db.origins[(nd.utc_day(RX_LIVE), 'MD5BBS', 'MD3BBS')]['n'], 1, 'live day untouched')
        pages = db.pages
        b._net_task(now=CUTOFF_TS + 10)
        b2 = box(db)
        b2._net_task(now=CUTOFF_TS + 20)
        self.assertEqual(db.pages, pages, 'done: never read again, also after a restart')

    def test_resume_after_restart(self):
        db = DB([old_row(i, RX_A) for i in range(1, 6)])
        b = box(db)
        b.NET_IMPORT_PAGE = 2
        b._net_import_step(db, CUTOFF_TS)
        self.assertEqual(db.hints[('import', 'paths')]['last_text'], f'{nd.utc_day(CUTOFF_TS)}|2')
        b2 = box(db)                                            # restart
        b2.NET_IMPORT_PAGE = 2
        run_import(b2, CUTOFF_TS + 3600)
        self.assertEqual(db.edges[(nd.utc_day(RX_A), 'MD3BBS', OWN)]['n'], 5, 'no mail twice, none lost')

    def test_db_off_is_not_done(self):
        db = DB([old_row(1, RX_A)])
        db.db = None
        b = box(db)
        run_import(b, CUTOFF_TS)
        self.assertNotEqual(getattr(b, '_net_import_state', None), 'done')
        self.assertEqual(db.pages, 0)
        self.assertNotIn(('import', 'paths'), db.hints)

    def test_older_than_keep_days_skipped(self):
        far = CUTOFF_TS - 401 * 86400
        far_mail = [r('MD3BBS', time.strftime('%y%m%d/%H%M', time.gmtime(far)))]
        db = DB([old_row(1, far, far_mail)])
        b = box(db)
        run_import(b, CUTOFF_TS)
        self.assertEqual(db.edges, {})


NOW = ts(2027, 1, 5, 12)


def with_suggestion(db):
    for row in orows('MD5BBS', 'MD3BBS', 10, 5, 3, start=NOW - 12 * 86400):
        db.origins[(row['day'], row['origin_call'], row['via_call'])] = row
    return db


class TestMonthlyPN(unittest.TestCase):

    def ready(self, db, sysop='MD7SYP'):
        b = box(db, sysop)
        b._net_import_state = 'done'
        return b

    def test_first_month_only_starts(self):
        db = with_suggestion(DB())
        b = self.ready(db)
        b._net_monthly_pn(db, NOW)
        b.queue_system_pn.assert_not_called()
        self.assertEqual(db.hints[('monthly', 'pn')]['last_text'], '2027-01')

    def test_next_month_once(self):
        db = with_suggestion(DB())
        db.hints[('monthly', 'pn')] = dict(state='new', last_text='2026-12')
        b = self.ready(db)
        b._net_monthly_pn(db, NOW)
        b._net_monthly_pn(db, NOW + 86400)
        b.queue_system_pn.assert_called_once()
        call, topic, text = b.queue_system_pn.call_args[0]
        self.assertEqual((call, topic), ('MD7SYP', 'Partner suggestions'))
        self.assertIn('Direct partner: MD5BBS', text)
        self.assertIn('no connection was made', text)

    def test_quiet_cases(self):
        for name, setup in (('no suggestion', lambda b, db: db.origins.clear()),
                            ('no sysop', lambda b, db: b._pms_cfg.update(sysop='')),
                            ('import running', lambda b, db: setattr(b, '_net_import_state', None)),
                            ('declined', lambda b, db: db.hints.update({('direct', 'MD5BBS'): dict(
                                state='declined', until_ts=nd.decline_until(NOW))}))):
            with self.subTest(name):
                db = with_suggestion(DB())
                db.hints[('monthly', 'pn')] = dict(state='new', last_text='2026-12')
                b = self.ready(db)
                setup(b, db)
                b._net_monthly_pn(db, NOW)
                b.queue_system_pn.assert_not_called()
                self.assertEqual(db.hints[('monthly', 'pn')]['last_text'], '2027-01', 'checked once a month')

    def test_from_the_daily_step(self):
        db = with_suggestion(DB())
        db.hints[('monthly', 'pn')] = dict(state='new', last_text='2026-12')
        db.hints[('import', 'paths')] = dict(state='done', last_text='x|0')
        b = box(db)
        b._net_task(now=NOW)
        b.queue_system_pn.assert_called_once()

    def test_text(self):
        sugs = [dict(kind='direct', subject='MD5BBS', n=50, days=10, share=0.25, hops=3, via='MD3BBS', med_s=7200,
                     how='mh'),
                dict(kind='second', subject='ABC.NLD.EU', n=30, via='MD3BBS'),
                dict(kind='partner_bad', subject='MD3BBS', reasons=['dup', 'conn'], offers=60, dup=55,
                     connects=12, conn_err=8)]
        text = nd.format_suggestions(sugs * 4)
        self.assertIn('50 mails on 10 days (25 %), 3 hops via MD3BBS, median 120 min, reachable: mh', text)
        self.assertIn('Second way: ABC.NLD.EU - 30 mails, all via MD3BBS', text)
        self.assertIn('55 of 60 offers were duplicates, 8 of 12 connects failed', text)
        self.assertIn('... and 2 more.', text)


if __name__ == '__main__':
    unittest.main()
