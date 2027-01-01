"""PRIO 86 (N150) message center: the adapter on DEV-BBS' read facade BbsCenterRead (BBS>GUI-61) - rows,
tree counts, list arguments, search query, paging. Tk-free, calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from gui.msgcenter import data_model as dm

ITEM = {'mid': 7, 'bid': '123_MD2BBS', 'typ': 'P', 'from_call': 'MD2ABC', 'from_bbs': 'MD2BBS.#HH.DEU.EU',
        'to_call': 'MD1HST', 'to_bbs': '', 'subject': 'Gr\xfc\xdfe'.encode('cp1252'), 'size': '1200',
        'ts': 1766500000, 'new': 1, 'flag': 'N', 'important': True, 'binary': False}


class TestRows(unittest.TestCase):
    def test_row(self):
        row = dm.row_of(ITEM)
        self.assertEqual(row['from'], 'MD2ABC@MD2BBS.#HH.DEU.EU')
        self.assertEqual(row['to'], 'MD1HST')
        self.assertEqual(row['subject'], 'Grüße')               # bytes from another box, guessed charset
        self.assertEqual(row['size'], 1200)
        self.assertEqual(row['time'], 1766500000.0)
        self.assertTrue(row['new'] and row['important'])

    def test_broken_row_no_crash(self):
        row = dm.row_of({'ts': 'x', 'size': 'y', 'subject': None})
        self.assertIsNone(row['time'])
        self.assertIsNone(row['size'])
        self.assertEqual(row['subject'], '')
        self.assertEqual(dm.row_of(None)['from'], '')

    def test_key(self):
        row = dm.row_of(ITEM)
        self.assertEqual(dm.key_of('pms_in', row), 7)
        self.assertEqual(dm.key_of('partner:MD2BBS', row), '123_MD2BBS')
        self.assertEqual(dm.key_of('hold', row), '123_MD2BBS')
        self.assertEqual(dm.key_of('trash', dm.row_of(dict(ITEM, tag='OUT'))), (7, 'OUT'))

    def test_db_time_texts_and_queue_fields(self):
        row = dm.row_of({'time': '2026-12-23 18:04:00', 'from_call': 'MD1HST', 'to_call': 'MD5XY',
                         'to_bbs_call': 'MD5BBS', 'tx_time': None})
        self.assertEqual(row['time'], 1798049040.0)          # UTC
        self.assertEqual(row['to'], 'MD5XY@MD5BBS')
        self.assertEqual(dm.row_of({'time': '26-12-23 18:04:00'})['time'], 1798049040.0)
        self.assertEqual(dm.row_of({'time': '2026-12-23 18:04:00.250000'})['time'], 1798049040.0)
        self.assertEqual(dm.row_of({'time': '23.12.26 18:04'})['time'], 1798049040.0)
        odd = dm.row_of({'time': 'gestern'})
        self.assertIsNone(odd['time'])
        self.assertEqual(odd['time_text'], 'gestern')


_TZ_PROBE = '''
import calendar, json, sys, time
sys.path[:0] = [sys.argv[1]]
time.tzset()
from gui.msgcenter import data_model as dm
text = '2026-12-24 17:30:00'
page = dm.ListPage()
page.own = 'MD1HST'
page.first_args('pms_in')
page.take({'items': [{'time': text, 'from_bbs': 'MD1HST'}, {'time': text, 'from_bbs': 'MD2BBS'}]}, 'pms_in')
print(json.dumps({'time': dm.row_of({'time': text})['time'], 'rx': dm.row_of({'rx_time': text})['time'],
                  'tx': dm.row_of({'tx_time': '2026-07-01 12:00:00'})['time'],
                  'num': dm.row_of({'rx_time': 12345.0})['time'], 'bad': dm.row_of({'rx_time': 'gestern'})['time'],
                  # GUI-172 / BBS-112: own local mail in the in table, out folders and trash OUT are local time
                  'own': dm.row_of({'time': text, 'from_bbs': 'MD1HST.#HH.DEU.EU'}, 'pms_in', 'md1hst-8')['time'],
                  'own_bytes': dm.row_of({'time': text, 'from_bbs': b'MD1HST-1'}, 'pms_in', 'MD1HST')['time'],
                  'other': dm.row_of({'time': text, 'from_bbs': 'MD1HSTX.#HH'}, 'pms_in', 'MD1HST')['time'],
                  'no_own': dm.row_of({'time': text, 'from_bbs': 'MD1HST'}, 'pms_in', '')['time'],
                  'sent': dm.row_of({'time': text}, 'sent')['time'],
                  'draft': dm.row_of({'time': text}, 'drafts', 'MD1HST')['time'],
                  'trash_out': dm.row_of({'time': text, 'tag': 'OUT'}, 'trash')['time'],
                  'trash_in': dm.row_of({'time': text, 'tag': 'IN', 'from_bbs': 'MD2BBS'}, 'trash', 'MD1HST')['time'],
                  'page': [r['time'] for r in page.rows],
                  'num_own': dm.row_of({'time': 99.0, 'from_bbs': 'MD1HST'}, 'pms_in', 'MD1HST')['time']}))
'''


class TestTimeZones(unittest.TestCase):
    """ KOORDINATION>GUI-169: the BBS DB is mixed - 'time' (R: line) is UTC, rx_time / tx_time are local time.
    The old way reads the DB text per field; the S2 facade's epoch numbers pass through. Fixed zone in a child. """

    def probe(self, tz):
        import json
        import os
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, '-c', _TZ_PROBE, root], env=dict(os.environ, TZ=tz), cwd=root,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_per_field_in_berlin(self):
        import calendar
        got = self.probe('Europe/Berlin')
        self.assertEqual(got['time'], calendar.timegm((2026, 12, 24, 17, 30, 0)))      # UTC as it is
        self.assertEqual(got['rx'], calendar.timegm((2026, 12, 24, 16, 30, 0)))        # winter: UTC+1
        self.assertEqual(got['tx'], calendar.timegm((2026, 7, 1, 10, 0, 0)))           # summer: UTC+2
        self.assertEqual((got['num'], got['bad']), (12345.0, None))

    def test_own_local_mail_and_out_table_in_berlin(self):
        """ KOORDINATION>GUI-172 (BBS-112): as the S2 facade - 'time' of an own local mail in the in table (from_bbs =
        own BBS, without region / SSID) and of the out table (out folders, trash OUT) is local time """
        import calendar
        got = self.probe('Europe/Berlin')
        utc, local = calendar.timegm((2026, 12, 24, 17, 30, 0)), calendar.timegm((2026, 12, 24, 16, 30, 0))
        for key in ('own', 'own_bytes', 'sent', 'draft', 'trash_out'):
            self.assertEqual(got[key], local, key)
        for key in ('other', 'no_own', 'trash_in'):
            self.assertEqual(got[key], utc, key)
        self.assertEqual(got['page'], [local, utc])                    # the list page knows the own call
        self.assertEqual(got['num_own'], 99.0)                         # epochs of the facade pass through

    def test_utc_host_same_for_all(self):
        got = self.probe('UTC')
        self.assertEqual(got['time'], got['rx'])


class TestTree(unittest.TestCase):
    def test_tree_from_answers(self):
        answers = {'folders': [{'id': 'pms_in', 'parent': 'pms', 'count': 18, 'new': 3},
                               {'id': 'fwd_q', 'parent': 'bbs', 'count': 7, 'new': 0}],
                   'rubrics': [{'rubric': 'TECHNIK', 'count': 9}],
                   'partners': [{'partner': 'MD2BBS', 'count': 5}]}
        tree = {t.id: t for t in dm.tree_from(answers, bbs_on=True)}
        self.assertEqual(tree['pms_in'].count, 3)
        self.assertEqual(tree['fwd_q'].count, 7)
        self.assertEqual(tree['rubric:TECHNIK'].total, 9)
        self.assertEqual(tree['partner:MD2BBS'].count, 5)

    def test_no_data(self):
        tree = dm.tree_from({'folders': None, 'rubrics': None, 'partners': None}, bbs_on=False)
        self.assertIn('pms_in', [t.id for t in tree])
        self.assertTrue(all(t.count == 0 for t in tree))


class TestListArgs(unittest.TestCase):
    def test_args(self):
        self.assertEqual(dm.list_args('pms_in'), {'folder': 'pms_in', 'before_id': None, 'limit': dm.PAGE})
        self.assertEqual(dm.list_args('rubric:TECHNIK')['rubric'], 'TECHNIK')
        self.assertNotIn('rubric', dm.list_args('rubric:*'))
        self.assertEqual(dm.list_args('partner:MD2BBS'), {'folder': 'fwd_q', 'before_id': None,
                                                           'limit': dm.PAGE, 'partner': 'MD2BBS'})
        self.assertEqual(dm.list_args('pms_in', {'subject': ' ', 'from': 'MD2ABC'})['query'], {'from': 'MD2ABC'})

    def test_search_query(self):
        self.assertEqual(dm.search_query('von:md2abc Treffen Samstag'), {'from': 'MD2ABC', 'subject': 'Treffen Samstag'})
        self.assertEqual(dm.search_query('to:MD1HST'), {'to': 'MD1HST'})
        self.assertEqual(dm.search_query('from: x'), {'subject': 'from: x'})
        self.assertEqual(dm.search_query(''), {})

    def test_search_in_text_only_in_db_folders(self):
        q = dm.search_query('an:md1hst Kabel', body=True, item_id='rubric:TECHNIK')
        self.assertEqual(q, {'to': 'MD1HST', 'text': 'Kabel', 'fields': ['subject', 'from', 'to', 'text']})
        self.assertEqual(dm.search_query('Kabel', body=True, item_id='partner:MD2BBS'), {'subject': 'Kabel'})
        self.assertEqual(dm.search_query('Kabel', body=True, item_id='trash'), {'subject': 'Kabel'})
        self.assertEqual(dm.list_args('sent', q)['query'], q)

    def test_page_knows_a_running_search(self):
        page = dm.ListPage()
        page.first_args('pms_in', {'text': 'x', 'fields': ['text']})
        page.take({'items': [], 'next': 80, 'done': False, 'scanned': 200}, 'pms_in', {'text': 'x', 'fields': ['text']})
        self.assertTrue(page.searching)
        self.assertEqual(page.more_args()['before_id'], 80)
        page.take({'items': [], 'next': None, 'done': True}, 'pms_in', {'text': 'x', 'fields': ['text']})
        self.assertFalse(page.searching)
        self.assertIsNone(page.more_args())


class TestPaging(unittest.TestCase):
    def test_pages_and_late_answer(self):
        page = dm.ListPage()
        args = page.first_args('pms_in')
        self.assertIsNone(args['before_id'])
        self.assertTrue(page.take({'items': [ITEM], 'next': 7, 'total': 2}, 'pms_in'))
        self.assertEqual(page.more_args()['before_id'], 7)
        self.assertTrue(page.take({'items': [dict(ITEM, mid=6)], 'next': None}, 'pms_in'))
        self.assertEqual([r['mid'] for r in page.rows], [7, 6])
        self.assertEqual(page.total, 2)                           # total only on the first page
        self.assertIsNone(page.more_args())
        page.first_args('pms_bl')
        self.assertFalse(page.take({'items': [ITEM]}, 'pms_in'))   # a late answer of the old folder
        self.assertEqual(page.rows, [])
        self.assertFalse(page.take({'items': [ITEM]}, 'pms_bl', {'subject': 'x'}))   # another search
        self.assertTrue(page.take(None, 'pms_bl'))
        self.assertTrue(page.failed)


class TestContract(unittest.TestCase):
    """ the folder ids of the tree are those of DEV-BBS' facade (BBS>GUI-64), the write actions its methods """
    PENDING = ()

    def test_folder_ids_known_to_the_facade(self):
        from bbs.bbs_center_facade import FOLDER_IDS
        from gui.msgcenter import folder_model as fm
        mine = [f for f in fm.FOLDER_IDS if f not in (fm.PMS_ROOT, fm.BBS_ROOT) and f not in self.PENDING]
        self.assertEqual([f for f in mine if f not in FOLDER_IDS], [])
        self.assertEqual([f for f in FOLDER_IDS if f not in fm.FOLDER_IDS], [])

    def test_write_methods_exist(self):
        from bbs.bbs_center_facade import BbsCenterWrite
        from gui.msgcenter import folder_model as fm
        from gui.msgcenter import write_model as wm
        writer = BbsCenterWrite(lambda: None)
        missing = [a for a in wm.METHOD if not wm.can(writer, a)]
        self.assertEqual(missing, [])                   # BBS-295 (b): hold by hand is there (bbs_hold_hand)
        self.assertTrue(wm.can(writer, fm.A_HOLD))

    def test_search_query_shape_taken_by_the_facade(self):
        from bbs.bbs_center_facade import _query
        q = dm.search_query('von:md2abc antenne kabel', body=True, item_id='pms_in')
        self.assertEqual(_query(q), {'from': 'MD2ABC', 'text': 'antenne kabel',
                                     'fields': ('subject', 'from', 'to', 'text')})
        self.assertEqual(_query(dm.list_args('pms_in', q)['query']), _query(q))


if __name__ == '__main__':
    unittest.main()
