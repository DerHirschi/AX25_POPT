"""PRIO 86 (KOORDINATION>BBS-77): read facade of the message center, bbs/bbs_center_facade.BbsCenterRead.
Fake DB and BBS with the query shapes of sql_db/db_bbs_read (bbs_web_*), pms_get_active_fwd_q_for_GUI, the trash
tables and BBSHold. Invented calls (MD<n>xxx)."""
import unittest
from types import SimpleNamespace as NS

from bbs import bbs_center_facade as cf
from tests.log_assert import assert_no_logs

OWN = ['MD1HST']


def in_row(mid, typ='P', to='MD1HST', frm='MD2ABC', subject=b'Hallo', new=1, flag='N'):
    return dict(mid=mid, bid=f'{mid}_MD2BBS', from_call=frm, from_bbs='MD2BBS', to_call=to, to_bbs='MD1BBS',
                subject=subject, size=100, time='t', rx_time='r', new=new, typ=typ, flag=flag,
                header=b'R:..', msg=b'text')


class FakeDB:
    def __init__(self, ins=(), outs=(), queue=(), trash=((), ())):
        self.ins, self.outs, self.queue, self.trash = list(ins), list(outs), list(queue), trash
        self.calls = []

    def _sel(self, typ, to_call, subject_like, exclude_flags):
        rows = [r for r in self.ins if r['typ'] == typ and r['flag'] not in exclude_flags]
        if to_call is not None:
            rows = [r for r in rows if r['to_call'] == to_call]
        if subject_like:
            rows = [r for r in rows if subject_like.lower() in r['subject'].decode().lower()]
        return rows

    def bbs_web_in_page(self, typ, to_call=None, subject_like=None, exclude_flags=(), before_id=None, limit=50):
        self.calls.append(('page', typ, to_call, before_id, limit))
        rows = sorted(self._sel(typ, to_call, subject_like, exclude_flags), key=lambda r: -r['mid'])
        if before_id is not None:
            rows = [r for r in rows if r['mid'] < before_id]
        return [tuple(r[k] for k in cf._IN_FIELDS) for r in rows[:limit]]

    def bbs_web_in_count(self, typ, to_call=None, subject_like=None, exclude_flags=(), new_only=False):
        rows = self._sel(typ, to_call, subject_like, exclude_flags)
        return len([r for r in rows if r['new']] if new_only else rows)

    def bbs_web_in_get(self, msg_id, typ, to_call=None, exclude_flags=()):
        for r in self._sel(typ, to_call, None, exclude_flags):
            if r['mid'] == msg_id:
                return tuple(r[k] for k in cf._IN_FIELDS + ('header', 'msg'))
        return None

    def bbs_web_out_page(self, from_call, exclude_flags=(), before_id=None, limit=50):
        rows = sorted([o for o in self.outs if o[2].split('-')[0] == from_call and o[7] not in exclude_flags],
                      key=lambda o: -o[0])
        if before_id is not None:
            rows = [o for o in rows if o[0] < before_id]
        return rows[:limit]

    def bbs_web_rubrics(self, typ='B', exclude_flags=(), limit=500):
        counts = {}
        for r in self._sel(typ, None, None, exclude_flags):
            counts[r['to_call']] = counts.get(r['to_call'], 0) + 1
        return sorted(counts.items())

    def pms_get_active_fwd_q_for_GUI(self):
        return list(self.queue)


def out_row(mid, flag, frm='MD1HST', to='MD5XY'):
    return (mid, f'{mid}_MD1BBS', frm, to, 'MD5BBS', b'Betreff', 't', flag)


def q_row(fwd_id, partner, flag='F', bid=None):
    return (fwd_id, bid or f'{fwd_id}_MD1BBS', 'MD1HST', 'MD1BBS', 'MD5XY', 'MD5BBS', partner, 'P', b'Sub', 10, flag,
            None)


class FakeHold:
    def __init__(self, entries=()):
        self.entries = list(entries)

    def list(self, limit):
        return self.entries[:limit]

    def view(self, bid):
        return next((dict(e, body=b'held') for e in self.entries if e['bid'] == bid), None)


def make(db, hold=(), snap=None, out_by_mid=None):
    out_by_mid = out_by_mid or {}
    bbs = NS(get_db=lambda: db, get_hold=lambda: FakeHold(hold), get_trash_tab_bbs=lambda: db.trash,
             get_status_snapshot=lambda: snap or {'new': 2, 'queue': 3, 'active': 1, 'hold': 0, 'fwd_on': True},
             get_sv_msg_fm_BID=lambda mid: out_by_mid.get(mid, {}),
             get_pn_msg_fm_BID=lambda bid: {'bid': bid, 'msg': b'q'} if bid.endswith('BBS') else {},
             get_out_msg_fm_BID=lambda bid: {},
             get_trash_msg_fm_BID=lambda mid, tag='IN': {'mid': mid, 'tag': tag})
    clock = [1000.0]
    face = cf.BbsCenterRead(lambda: bbs, own_calls=lambda: list(OWN), clock=lambda: clock[0])
    return face, clock


class TestFolders(unittest.TestCase):
    def test_tree_and_counts(self):
        db = FakeDB(ins=[in_row(1), in_row(2, new=0), in_row(3, to='MD9OTH'), in_row(4, typ='B', to='TECHNIK'),
                         in_row(5, flag='DL'), in_row(6, flag='H')],
                    queue=[q_row(1, 'MD2BBS'), q_row(2, 'MD2BBS', flag='S+'), q_row(3, 'MD4BBS', flag='$')])
        face, _clock = make(db, hold=[{'bid': 'X_MD3BBS', 'frm': 'MD3', 'to': 'MD1', 'subject': 'a'}])
        tree = {f['id']: f for f in face.folders()}
        self.assertEqual(tuple(tree), cf.FOLDER_IDS)
        self.assertEqual((tree['pms_in']['count'], tree['pms_in']['new']), (2, 1))
        self.assertEqual(tree['bbs_pn']['count'], 3)            # DL and H never in a mail folder
        self.assertEqual((tree['pms_bl']['count'], tree['bbs_bl']['count']), (1, 1))
        self.assertEqual(tree['fwd_q']['count'], 2)             # S+ is done
        self.assertEqual(tree['hold']['count'], 1)
        self.assertTrue(tree['templates']['available'])
        self.assertFalse(tree['important']['available'])
        self.assertTrue(tree['drafts']['available'])

    def test_counts_cached_5s(self):
        db = FakeDB(ins=[in_row(1)])
        face, clock = make(db)
        self.assertEqual(face.folders()[0]['count'], 1)
        db.ins.append(in_row(2))
        clock[0] += 4
        self.assertEqual(face.folders()[0]['count'], 1)
        clock[0] += 2
        self.assertEqual(face.folders()[0]['count'], 2)


class TestList(unittest.TestCase):
    def test_own_inbox_pages(self):
        db = FakeDB(ins=[in_row(i) for i in range(1, 8)] + [in_row(9, to='MD9OTH')])
        face, _ = make(db)
        page = face.list('pms_in', limit=3)
        self.assertEqual([i['mid'] for i in page['items']], [7, 6, 5])
        self.assertEqual((page['next'], page['total']), (5, 7))
        page2 = face.list('pms_in', before_id=page['next'], limit=3)
        self.assertEqual([i['mid'] for i in page2['items']], [4, 3, 2])
        self.assertIsNone(page2['total'])
        last = face.list('pms_in', before_id=2, limit=3)
        self.assertEqual(([i['mid'] for i in last['items']], last['next']), ([1], None))

    def test_never_a_foreign_pn_in_the_own_inbox(self):
        db = FakeDB(ins=[in_row(1, to='MD9OTH')])
        face, _ = make(db)
        self.assertEqual(face.list('pms_in')['items'], [])
        self.assertIsNone(face.read('pms_in', 1))
        self.assertEqual(face.read('bbs_pn', 1)['to_call'], 'MD9OTH')      # the sysop's BBS folder

    def test_several_own_calls_merged(self):
        OWN.append('MD1ZWO')
        self.addCleanup(OWN.remove, 'MD1ZWO')
        db = FakeDB(ins=[in_row(1), in_row(2, to='MD1ZWO'), in_row(3)])
        face, _ = make(db)
        self.assertEqual([i['mid'] for i in face.list('pms_in')['items']], [3, 2, 1])
        self.assertEqual(face.list('pms_in')['total'], 3)

    def test_bulletins_by_rubric_and_query(self):
        db = FakeDB(ins=[in_row(1, typ='B', to='TECHNIK', subject=b'Antenne'),
                         in_row(2, typ='B', to='ALLE', subject=b'Treffen'),
                         in_row(3, typ='B', to='TECHNIK', subject=b'Kabel', frm='MD3XYZ')])
        face, _ = make(db)
        self.assertEqual([i['mid'] for i in face.list('pms_bl', rubric='technik')['items']], [3, 1])
        self.assertEqual([i['mid'] for i in face.list('pms_bl', query={'subject': 'tref'})['items']], [2])
        self.assertEqual([i['mid'] for i in face.list('bbs_bl', query={'from': 'md3'})['items']], [3])
        self.assertEqual(face.rubrics(), [{'rubric': 'ALLE', 'count': 1}, {'rubric': 'TECHNIK', 'count': 2}])

    def test_out_folders_by_flag(self):
        db = FakeDB(outs=[out_row(1, 'E'), out_row(2, 'F'), out_row(3, 'S+'), out_row(4, 'S-'), out_row(5, 'DL'),
                          out_row(6, 'E', frm='MD9OTH'), out_row(7, 'VL')])
        face, _ = make(db)
        self.assertEqual([i['mid'] for i in face.list('drafts')['items']], [1])
        self.assertEqual([i['mid'] for i in face.list('outbox')['items']], [2])
        self.assertEqual([i['mid'] for i in face.list('sent')['items']], [4, 3])
        self.assertEqual([i['mid'] for i in face.list('templates')['items']], [7])

    def test_queue_by_partner(self):
        db = FakeDB(queue=[q_row(1, 'MD2BBS'), q_row(2, 'MD4BBS', flag='SW'), q_row(3, 'MD2BBS', flag='H'),
                           q_row(4, 'MD2BBS', flag='S=')])
        face, _ = make(db)
        self.assertEqual([i['fwd_id'] for i in face.list('fwd_q')['items']], [4, 2, 1])
        self.assertEqual([i['fwd_id'] for i in face.list('fwd_q', partner='md2bbs')['items']], [4, 1])
        self.assertEqual(face.queue_partners(), [{'partner': 'MD2BBS', 'count': 2}, {'partner': 'MD4BBS', 'count': 1}])
        self.assertEqual(face.read('fwd_q', '1_MD1BBS')['msg'], b'q')

    def test_trash_and_hold(self):
        db = FakeDB(trash=([(7, 'B7', 'MD2', 'X', 'MD1')], [(3, 'B3', 'MD1', 'X', 'MD5')]))
        face, _ = make(db, hold=[{'bid': 'H1_MD3BBS', 'frm': 'MD3', 'to': 'MD1', 'subject': 'a'}])
        trash = face.list('trash')['items']
        self.assertEqual([(i['mid'], i['tag']) for i in trash], [(7, 'IN'), (3, 'OUT')])
        self.assertEqual(face.read('trash', (3, 'OUT')), {'mid': 3, 'tag': 'OUT', 'folder': 'trash'})
        self.assertIsNone(face.read('trash', 3))
        self.assertEqual(face.list('hold')['items'][0]['bid'], 'H1_MD3BBS')
        self.assertEqual(face.read('hold', 'H1_MD3BBS')['body'], b'held')

    def test_unknown_and_not_yet(self):
        face, _ = make(FakeDB())
        for folder in ('nope', 'important'):
            self.assertIsNone(face.list(folder))
            self.assertIsNone(face.read(folder, 1))

    def test_limits(self):
        db = FakeDB(ins=[in_row(i) for i in range(1, 5)])
        face, _ = make(db)
        face.list('pms_in', limit=10_000)
        face.list('pms_in', limit=True)
        face.list('pms_in', before_id=-3)
        self.assertEqual([c[3:] for c in db.calls], [(None, 100), (None, 50), (None, 50)])


class TestRead(unittest.TestCase):
    def test_in_mail_with_text(self):
        face, _ = make(FakeDB(ins=[in_row(5)]))
        mail = face.read('pms_in', 5)
        self.assertEqual((mail['msg'], mail['header'], mail['folder']), (b'text', b'R:..', 'pms_in'))
        self.assertIsNone(face.read('pms_in', True))
        self.assertIsNone(face.read('pms_in', 99))

    def test_out_mail_only_own(self):
        own = {1: {'mid': 1, 'from_call': 'MD1HST-2', 'msg': b'x'}, 2: {'mid': 2, 'from_call': 'MD9OTH'}}
        face, _ = make(FakeDB(), out_by_mid=own)
        self.assertEqual(face.read('drafts', 1)['msg'], b'x')
        self.assertIsNone(face.read('drafts', 2))


class TestFailClosed(unittest.TestCase):
    def test_no_bbs_no_db(self):
        face = cf.BbsCenterRead(lambda: None, own_calls=lambda: OWN)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(face.folders())
        face = cf.BbsCenterRead(lambda: NS(get_db=lambda: None), own_calls=lambda: OWN)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(face.list('pms_in'))

    def test_db_error_is_none(self):
        db = FakeDB()

        def boom(*_a, **_k):
            raise RuntimeError('db down')
        db.bbs_web_in_page = boom
        face, _ = make(db)
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertIsNone(face.list('pms_in'))
        self.assertNotIn('db down', ''.join(logs.output))

    def test_status(self):
        face, _ = make(FakeDB())
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.assertEqual(face.status(), {'new': 2, 'queue': 3, 'active': 1, 'hold': 0, 'fwd_on': True})


class TestWebOutboxHidesTemplates(unittest.TestCase):
    def test_vl_not_in_the_web_outbox(self):
        from bbs.bbs_web_facade import BbsWebFacade
        db = FakeDB(outs=[out_row(1, 'VL'), out_row(2, 'F')])
        self.assertEqual([i['mid'] for i in BbsWebFacade(db).outbox('MD1HST')['items']], [2])


class TestReadOnly(unittest.TestCase):
    def test_no_write_names(self):
        import inspect
        src = inspect.getsource(cf)
        for word in ('INSERT', 'UPDATE', 'DELETE', '_commit_query', 'set_', 'apply('):
            self.assertNotIn(word, src, word)


if __name__ == '__main__':
    unittest.main()
