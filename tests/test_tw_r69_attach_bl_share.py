"""
Testwache R69 hunt PRIO 88 (bbs_forward.md 3.10 "Bulletin files", SECURITY>KOORDINATION-417, blind against the
spec text): a flood of bulletin files from the whole network never stops the PN files to this station - at most
BL_FILES_PER_DAY (50) bulletin files a day, PN files keep the limits for all files together (100 a day, 20 per
sender); a sender may also be named like an own call. Real SevenPlusInbox in a temp folder, calls invented.
"""
import shutil
import tempfile
import unittest

from bbs import bbs_7plus_rx as rx
from test_bbs_attach_bulletin_r69 import one_part


class Share(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.box = rx.SevenPlusInbox(self.tmp + '/files', lambda: ['MD1ABC'], unzip_on=lambda: False,
                                     clock=lambda: 1_800_000_000.0, worker=False)
        self.n = 0

    def offer(self, typ, sender, receiver):
        self.n += 1
        mail = dict(message_type=typ, sender=sender, receiver=receiver, bid_mid=f'TW{self.n}_X',
                    msg=one_part(self.n))
        self.box.offer(mail)
        self.box.process()

    def stored(self, typ):
        return sum(1 for e in self.box.files() if bool(e.get('bl')) == (typ == 'B'))

    def test_bulletin_flood_leaves_pn_files(self):
        for s in range(8):                               # 8 senders x 10 bulletin files = 80 offered
            for _ in range(10):
                self.offer('B', f'MD{s % 9 + 1}FL{s}', 'ALL')
        self.assertEqual(self.stored('B'), rx.BL_FILES_PER_DAY, 'bulletin files a day')
        for s in range(3):                               # 3 senders x 15 PN files
            for _ in range(15):
                self.offer('P', f'MD{s + 5}PN', 'MD1ABC')
        self.assertEqual(self.stored('P'), 45, 'PN files stopped by the bulletin flood')

    def test_bulletin_sender_named_like_own_call_is_still_a_bulletin(self):
        for _ in range(rx.BL_FILES_PER_DAY + 5):
            self.offer('B', 'MD1ABC', 'ALL')
        self.assertLessEqual(self.stored('B'), rx.BL_FILES_PER_DAY)
        self.assertEqual(self.stored('P'), 0)


if __name__ == '__main__':
    unittest.main()
