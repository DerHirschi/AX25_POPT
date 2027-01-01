"""BBS-295 (user, KOORDINATION>BBS-295): the message center's list - right click 'Copy BID' and 'Copy sender
address' (CALL@BBS.#HIER.ARCHIE) in every folder, local and remote alike (the clipboard is this computer's, no
query goes to the core). The out folders (Drafts / Outbox / Sent / Templates) now carry size and from_bbs
(bbs_web_out_page wide): their column 'Size' was empty and their sender had no box. Over the facade stand-in of
test_gui_msgcenter_port (Tk, xvfb). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.msgcenter import center_win as cw
from gui.msgcenter import data_model as dm
from test_gui_msgcenter_r75_114 import _Win

ADDR = 'MD5ITA@MD5BBS.#ROM.ITA.EU'


class TestCopy(_Win):
    def rows(self, rows):
        self.win._rows = [dict(dm.row_of({}), **r) for r in rows]

    def clip(self):
        return self.win.clipboard_get()

    def test_entries_there_and_copy_the_row(self):
        t = self.win._getTabStr
        self.rows([{'bid': '4711_MD5BBS', 'from': ADDR}])
        lines = self.menu()
        self.assertTrue(lines[t('mc_rm_copy_bid')])
        self.assertTrue(lines[t('mc_rm_copy_from')])
        sent = len(self.client.queries)
        self.assertTrue(self.win.copy_bid('0'))
        self.assertEqual(self.clip(), '4711_MD5BBS')
        self.assertTrue(self.win.copy_sender('0'))
        self.assertEqual(self.clip(), ADDR)
        self.assertEqual(len(self.client.queries), sent)            # nothing asked of the core

    def test_remote_the_same(self):
        self.rows([{'bid': '4712_MD5BBS', 'from': ADDR}])
        with mock.patch.object(cw, 'remote', return_value=True):
            self.assertTrue(self.win.copy_bid('0'))
            self.assertEqual(self.clip(), '4712_MD5BBS')
            self.assertTrue(self.win.copy_sender('0'))
            self.assertEqual(self.clip(), ADDR)

    def test_every_folder(self):
        t = self.win._getTabStr
        self.rows([{'bid': '4713_MD5BBS', 'from': ADDR}])
        for folder in ('pms_in', 'important', 'pms_bl', 'archive', 'drafts', 'templates', 'outbox', 'sent',
                       'trash', 'bbs_pn', 'bbs_bl', 'fwd_q', 'hold', 'rubric:ALLE', 'partner:MD2BBS'):
            self.win._item = folder
            with self.subTest(folder=folder):
                lines = self.menu()
                self.assertTrue(lines[t('mc_rm_copy_bid')])
                self.assertTrue(lines[t('mc_rm_copy_from')])

    def test_greyed_without_value_and_unknown_row(self):
        t = self.win._getTabStr
        self.rows([{'bid': '', 'from': ''}])
        lines = self.menu()
        self.assertFalse(lines[t('mc_rm_copy_bid')])
        self.assertFalse(lines[t('mc_rm_copy_from')])
        self.win.clipboard_clear()
        self.win.clipboard_append('before')
        self.assertFalse(self.win.copy_bid('0'))
        self.assertFalse(self.win.copy_sender('7'))
        self.assertFalse(self.win.copy_bid('x'))
        self.assertEqual(self.clip(), 'before')                     # nothing overwritten


class TestOutRows(unittest.TestCase):
    """ the out folders' row: size and the full sender (bbs_center_facade._OUT_FIELDS with bbs_web_out_page wide) """

    def test_size_and_sender_of_an_out_row(self):
        from bbs.bbs_center_facade import _OUT_FIELDS
        raw = (5, '5_MD1BBS', 'MD1HST', 'MD5ITA', 'MD5BBS.#ROM.ITA.EU', b'Sub', '2026-12-31 10:00:00', 'S+', 321,
               'MD1BBS.#BLN.DEU.EU')
        row = dm.row_of(dict(zip(_OUT_FIELDS, raw)), 'sent')
        self.assertEqual(row['size'], 321)
        self.assertEqual(row['from'], 'MD1HST@MD1BBS.#BLN.DEU.EU')
        self.assertEqual(row['to'], 'MD5ITA@MD5BBS.#ROM.ITA.EU')

    def test_counter_check_the_old_fields(self):
        old = ('mid', 'bid', 'from_call', 'to_call', 'to_bbs', 'subject', 'time', 'flag')
        raw = (5, '5_MD1BBS', 'MD1HST', 'MD5ITA', 'MD5BBS', b'Sub', '2026-12-31 10:00:00', 'S+')
        row = dm.row_of(dict(zip(old, raw)), 'sent')
        self.assertIsNone(row['size'])                              # what the column showed: nothing
        self.assertEqual(row['from'], 'MD1HST')


if __name__ == '__main__':
    unittest.main()
