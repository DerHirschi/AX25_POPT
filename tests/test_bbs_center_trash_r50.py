"""R50 (KOORDINATION, Nebenbefund MC-2): the trash of the message center. The DB gives both trash tables in ascending
id order; the facade cut each one to SCAN_MAX BEFORE sorting, so with more than 2000 deleted mails the NEWEST ones
were never shown and the count said 2000 - without any hint. Now: newest first over the whole table, the true total
(the center shows 'x of N' and 'Load more'), and every mail is reachable page by page; in and out mails have their
own id counters, a page boundary on a shared id loses none. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest

from bbs import bbs_center_facade as cf
from tests import test_bbs_center_facade as tf


def tables(n_in, n_out):
    tab_in = [(mid, f'{mid}_MD2BBS', 'MD2ABC', 'MD2BBS', 'MD1HST') for mid in range(1, n_in + 1)]      # ORDER BY id
    tab_out = [(mid, f'{mid}_MD1BBS', 'MD1HST', 'MD1BBS', 'MD5XY') for mid in range(1, n_out + 1)]
    return tab_in, tab_out


class TestTrashBeyondScanMax(unittest.TestCase):
    def face(self, n_in, n_out):
        db = tf.FakeDB(trash=tables(n_in, n_out))
        return tf.make(db)[0]

    def test_newest_first_and_true_total(self):
        face = self.face(cf.SCAN_MAX + 500, 3)
        page = face.list('trash')
        self.assertEqual((page['items'][0]['mid'], page['items'][0]['tag']), (cf.SCAN_MAX + 500, 'IN'))
        self.assertEqual(page['total'], cf.SCAN_MAX + 503)
        self.assertIsNotNone(page['next'])

    def test_every_mail_reachable_page_by_page(self):
        face = self.face(cf.SCAN_MAX + 30, 120)          # ids 1..120 in both tables: shared ids on page boundaries
        seen, before = [], None
        for _ in range(200):
            page = face.list('trash', before_id=before, limit=cf.MAX_LIMIT)
            seen += [(i['mid'], i['tag']) for i in page['items']]
            before = page['next']
            if before is None:
                break
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(seen), cf.SCAN_MAX + 30 + 120)
        self.assertEqual(seen, sorted(seen, key=lambda k: (k[0], k[1] == 'IN'), reverse=True))

    def test_read_key_unchanged(self):
        face = self.face(5, 2)
        item = face.list('trash')['items'][0]
        self.assertEqual(face.read('trash', (item['mid'], item['tag'])), {'mid': 5, 'tag': 'IN', 'folder': 'trash'})


if __name__ == '__main__':
    unittest.main()
