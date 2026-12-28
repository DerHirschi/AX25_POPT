"""PRIO 121 (live log 28.12., anonymised): a held passive PN showed no text in the message center although the text
was in the DB. BBSHold.view() gives the text as 'body' and the addresses as 'frm'/'to', the time as 'rx_ts'; the
center's preview reads 'msg', its head 'from_call'/'to_call' and a time field. The read facade now gives a held mail
in the shape of the other folders, as the hold list already did for the addresses. Invented calls (MD<n>xxx)."""
import unittest

from gui.msgcenter import data_model as dm
from gui.msgcenter.center_win import MessageCenter
from tests.test_bbs_center_facade import FakeDB, make

TEXT = b'Hallo,\rdie Antwort steht hier.\r73 de MD3ABC\r' * 400       # ~19 KB like the live mail
VIEW = {'msgid': 7, 'bid': '62_MD3BBS', 'typ': 'P', 'frm': 'MD3ABC@MD3BBS', 'to': 'MD2XYZ@MD2BBS',
        'subject': 'Antwort', 'size': len(TEXT), 'reason': 'passive_pn', 'reason_arg': '', 'rx_ts': 1798416944.0,
        'header': b'R:261228/0015Z @:MD3BBS\r', 'body': TEXT, 'path': '', 'flag': 'H'}


class HeldMailRead(unittest.TestCase):
    def read(self):
        face, _ = make(FakeDB(), hold=[{k: v for k, v in VIEW.items() if k not in ('header', 'body', 'path', 'flag')}])
        face._bbs().get_hold = lambda: type('H', (), {'view': staticmethod(lambda bid: dict(VIEW)),
                                                     'list': staticmethod(lambda n: [])})()
        return face.read('hold', '62_MD3BBS')

    def test_preview_shows_the_text(self):
        mail = self.read()
        self.assertEqual(MessageCenter.preview_text(mail), TEXT.decode().replace('\r', '\n'))

    def test_head_from_to_time(self):
        row = dm.row_of(self.read(), 'hold')
        self.assertEqual((row['from'], row['to'], row['time']), ('MD3ABC@MD3BBS', 'MD2XYZ@MD2BBS', 1798416944.0))

    def test_hold_fields_stay(self):
        mail = self.read()
        self.assertEqual((mail['body'], mail['reason'], mail['folder']), (TEXT, 'passive_pn', 'hold'))

    def test_list_row_has_the_time(self):
        face, _ = make(FakeDB(), hold=[{k: v for k, v in VIEW.items() if k not in ('header', 'body')}])
        self.assertEqual(dm.row_of(face.list('hold')['items'][0], 'hold')['time'], 1798416944.0)


if __name__ == '__main__':
    unittest.main()
