"""
B9 (LUECKEN_AUDIT_GESAMT): the BBS repair B0.17 (doc/Scripts/bbs_cleanup_b017.py) marks a mail whose text it could
not restore in full with 'TEXT_INCOMPLETE' in pms_in_mark; PoPT never showed it. The read facade of the message
center now says it in 'text_incomplete' (the display: DEV-GUI-2). Fake DB of test_bbs_center_facade; calls MD<n>xxx.
"""
import unittest

from bbs import bbs_center_facade as cf
from tests.log_assert import assert_no_logs
from tests.test_bbs_center_facade import FakeDB, in_row, make


class MarksDB(FakeDB):
    def __init__(self, *a, in_marks=None, broken=False, **kw):
        super().__init__(*a, **kw)
        self.in_marks, self.broken = in_marks or {}, broken

    def bbs_get_in_marks(self, bid):
        if self.broken:
            raise RuntimeError('db down')
        return sorted(self.in_marks.get(bid, ()))


class TextIncomplete(unittest.TestCase):
    def test_marked_mail(self):
        db = MarksDB(ins=[in_row(5), in_row(6)], in_marks={'5_MD2BBS': {'TEXT_INCOMPLETE', 'PF_HEARD:MD3XYZ'}})
        face, _ = make(db)
        self.assertIs(face.read('pms_in', 5)['text_incomplete'], True)
        self.assertIs(face.read('pms_in', 6)['text_incomplete'], False)
        self.assertEqual(cf.MARK_TEXT_INCOMPLETE, 'TEXT_INCOMPLETE')

    def test_same_name_as_the_repair_tool(self):
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'doc', 'Scripts',
                            'bbs_cleanup_b017.py')
        with open(path, encoding='utf-8') as file:
            self.assertIn(f"MARK_TEXT_INCOMPLETE = '{cf.MARK_TEXT_INCOMPLETE}'", file.read())

    def test_no_marks_api_or_error(self):
        face, _ = make(FakeDB(ins=[in_row(5)]))
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertIs(face.read('pms_in', 5)['text_incomplete'], False)
        face, _ = make(MarksDB(ins=[in_row(5)], broken=True))
        with self.assertLogs('PoPT', 'WARNING'):
            mail = face.read('pms_in', 5)
        self.assertEqual((mail['msg'], mail['text_incomplete']), (b'text', False))     # still shown


if __name__ == '__main__':
    unittest.main()
