import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 88 stage 5 (KOORDINATION>GUI-201): the model of the window 'Received files' (gui/msgcenter/attach_model.py)
- rows of bbs.attach_files / bbs.attach_pending (newest first, missing parts from the found ones, the facade's
missing / expires once it gives them), the status text, the name suggested for saving (no path, no control
characters), the download in pieces of bbs.attach_get: offsets, size and eof checked, written to '<target>.part'
(0600) and moved only at the end, a failure or cancel removes the .part, done exactly once; over a network the
facade is local only (local() False). Calls invented (MD<n>xxx). Tk-free."""
import base64
import os
import shutil
import stat
import tempfile
import unittest
from types import SimpleNamespace

from gui.msgcenter import attach_model as am

TR = {'mc_files_st_ok': 'ok', 'mc_files_st_repaired': 'repaired', 'mc_files_st_unpacked': 'unpacked ({})',
      'mc_files_st_refused': 'refused: {}'}.get


def file_row(**kw):
    row = {'file': 'bild.jpg', 'files': [], 'bytes': 61000, 'sender': 'MD2XYZ', 'receiver': 'MD1ABC',
           'time': 1766750000.0, 'bids': ['MD2XYZ_1', ''], 'repaired': False, 'unzip': ''}
    row.update(kw)
    return row


class TestRows(unittest.TestCase):

    def test_files_newest_first_and_plain(self):
        rows = am.file_rows([file_row(file='a.txt'), file_row(file='b.zip', unzip='ok', files=['b_zip/x.txt']),
                             {'file': ''}, 'junk'])
        self.assertEqual([r['file'] for r in rows], ['b.zip', 'a.txt'])
        self.assertEqual(rows[1]['bids'], ['MD2XYZ_1'])
        self.assertEqual(rows[0]['files'], ['b_zip/x.txt'])
        self.assertEqual(am.file_rows(None), [])

    def test_status(self):
        self.assertEqual(am.status(file_row(), TR), 'ok')
        self.assertEqual(am.status(file_row(unzip='ok', files=['a', 'b']), TR), 'unpacked (2)')
        self.assertEqual(am.status(file_row(unzip='refused: too many entries'), TR), 'refused: too many entries')
        self.assertEqual(am.status(file_row(repaired=True), TR), 'ok, repaired')

    def test_pending_missing_from_found(self):
        rows = am.pending_rows([{'name83': 'KARTE.PNG', 'sender': 'MD4QRP', 'receiver': 'MD1ABC', 'size': 70000,
                                 'total': 9, 'parts': [1, 2, 3], 'first': 20.0},
                                {'name83': 'A.TXT', 'total': 2, 'parts': [2], 'first': 10.0}])
        self.assertEqual([r['name'] for r in rows], ['A.TXT', 'KARTE.PNG'])       # oldest first
        self.assertEqual((rows[1]['found'], rows[1]['total'], rows[1]['missing']), (3, 9, [4, 5, 6, 7, 8, 9]))
        self.assertEqual(am.ranges(rows[1]['missing']), '4-9')
        self.assertIsNone(rows[1]['expires'])

    def test_pending_takes_the_facade_fields(self):
        """ decision GUI-205 (6): DEV-BBS adds missing and expires - taken as given """
        rows = am.pending_rows([{'name83': 'A', 'total': 5, 'parts': [1], 'missing': [3], 'expires': 99.0}])
        self.assertEqual((rows[0]['missing'], rows[0]['expires']), ([3], 99.0))

    def test_ranges(self):
        self.assertEqual(am.ranges([1, 2, 3, 5, 7, 8]), '1-3, 5, 7-8')
        self.assertEqual(am.ranges([]), '')

    def test_safe_name(self):
        for name, want in (('b_zip/sub/x.txt', 'x.txt'), ('..\\..\\evil.exe', 'evil.exe'), ('../', 'file'),
                           ('a\x00b\x1b.txt', 'ab.txt'), ('...', 'file'), ('con:name?.txt', 'conname.txt')):
            with self.subTest(name):
                self.assertEqual(am.safe_name(name), want)
        long = am.safe_name('x' * 300 + '.jpg')
        self.assertEqual((len(long), long[-4:]), (am.NAME_MAX, '.jpg'))

    def test_sizes_and_times(self):
        self.assertEqual((am.fmt_size(999), am.fmt_size(61000), am.fmt_size(None), am.fmt_size(True)),
                         ('999 B', '61.0 kB', '', ''))
        self.assertEqual(am.fmt_time(None), '')


class Book:
    """ the core's answers of bbs.attach_get for one file, delivered when the test says (as query_async) """

    def __init__(self, data: bytes, size=None):
        self.data, self.size = data, len(data) if size is None else size
        self.asked, self.waiting = [], []
        self.refuse = False

    def ask(self, query, done, /, **args):
        self.asked.append((query, args))
        if self.refuse:
            return 0
        self.waiting.append((done, args))
        return len(self.asked)

    def answer(self, edit=None):
        done, args = self.waiting.pop(0)
        piece = self.data[args['offset']:args['offset'] + args['length']]
        value = {'file': args['name'], 'size': self.size, 'offset': args['offset'],
                 'data': base64.b64encode(piece).decode('ascii'), 'eof': args['offset'] + len(piece) >= self.size}
        if edit:
            edit(value)
        done(True, '', value)

    def run(self):
        while self.waiting:
            self.answer()


class TestDownload(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_rx_files_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.target = os.path.join(self.dir, 'out.bin')
        self.got, self.progress = [], []

    def dl(self, book, size=None):
        dl = am.Download(None, 'bild.jpg', self.target, size, lambda d, s: self.progress.append((d, s)),
                         lambda ok, err: self.got.append((ok, err)), ask=book.ask)
        dl.start()
        return dl

    def test_pieces_to_the_target_at_the_end(self):
        data = bytes(range(256)) * 300             # 76.8 kB: three pieces
        book = Book(data)
        self.dl(book, len(data))
        self.assertTrue(os.path.exists(self.target + '.part'))
        self.assertFalse(os.path.exists(self.target))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(self.target + '.part').st_mode), 0o600)
        book.run()
        self.assertEqual(self.got, [(True, '')])
        with open(self.target, 'rb') as fh:
            self.assertEqual(fh.read(), data)
        self.assertFalse(os.path.exists(self.target + '.part'))
        self.assertEqual([a['offset'] for _n, a in book.asked], [0, am.GET_MAX, 2 * am.GET_MAX])
        self.assertEqual(self.progress[-1], (len(data), len(data)))

    def test_one_at_a_time(self):
        book = Book(b'x' * (am.GET_MAX + 5))
        self.dl(book)
        self.assertEqual(len(book.waiting), 1)
        book.answer()
        self.assertEqual(len(book.waiting), 1)

    def test_size_changed_aborts(self):
        book = Book(b'abc' * 20000)
        self.dl(book, 99)
        book.answer()
        self.assertEqual(self.got, [(False, 'the file changed')])
        self.assertFalse(os.path.exists(self.target + '.part'))
        self.assertFalse(os.path.exists(self.target))

    def test_wrong_offset_and_bad_data_abort(self):
        for edit in (lambda v: v.update(offset=5), lambda v: v.update(data='!!notbase64'),
                     lambda v: v.update(data=base64.b64encode(b'y' * (am.GET_MAX + 1)).decode())):
            with self.subTest(edit):
                self.got = []
                book = Book(b'z' * 100)
                self.dl(book)
                book.answer(edit)
                self.assertEqual(self.got, [(False, 'unexpected answer')])
                self.assertFalse(os.path.exists(self.target + '.part'))

    def test_failed_answer_reason_once(self):
        book = Book(b'z' * 100)
        self.dl(book)
        done, _args = book.waiting.pop()
        done(False, 'not in the file index', None)
        done(True, '', {})                         # a late second answer changes nothing
        self.assertEqual(self.got, [(False, 'not in the file index')])

    def test_not_sent(self):
        book = Book(b'z')
        book.refuse = True
        self.dl(book)
        self.assertEqual(self.got, [(False, 'no connection to the core')])
        self.assertFalse(os.path.exists(self.target + '.part'))

    def test_existing_part_neither_overwritten_nor_removed(self):
        """ SEC-418: a file of the .part name (left over, or planted) stays as it is; the download fails """
        with open(self.target + '.part', 'wb') as fh:
            fh.write(b'other')
        book = Book(b'x' * 100)
        self.dl(book, 100)
        book.run()
        self.assertEqual(len(self.got), 1)
        self.assertFalse(self.got[0][0])
        self.assertIn('exists', self.got[0][1])
        with open(self.target + '.part', 'rb') as fh:
            self.assertEqual(fh.read(), b'other')
        self.assertFalse(os.path.exists(self.target))

    @unittest.skipUnless(hasattr(os, 'symlink') and os.name == 'posix', 'symlinks')
    def test_link_as_part_not_followed(self):
        victim = os.path.join(self.dir, 'victim')
        with open(victim, 'wb') as fh:
            fh.write(b'keep')
        os.symlink(victim, self.target + '.part')
        book = Book(b'x' * 100)
        self.dl(book, 100)
        book.run()
        self.assertFalse(self.got[0][0])
        with open(victim, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')
        self.assertTrue(os.path.islink(self.target + '.part'))

    def test_cancel_no_done_part_removed(self):
        book = Book(b'z' * (am.GET_MAX * 2))
        dl = self.dl(book)
        book.answer()
        dl.cancel()
        book.run()
        self.assertEqual(self.got, [])
        self.assertFalse(os.path.exists(self.target + '.part'))
        self.assertFalse(os.path.exists(self.target))

    def test_too_big_not_started(self):
        book = Book(b'')
        self.dl(book, am.FILE_MAX + 1)
        self.assertEqual((self.got, book.asked), ([(False, 'too big')], []))

    def test_empty_file(self):
        book = Book(b'')
        self.dl(book, 0)
        book.run()
        self.assertEqual(self.got, [(True, '')])
        self.assertEqual(os.path.getsize(self.target), 0)

    def test_unwritable_target(self):
        book = Book(b'z')
        am.Download(None, 'a', os.path.join(self.dir, 'no', 'such', 'dir', 'x'), None, None,
                    lambda ok, err: self.got.append((ok, err)), ask=book.ask).start()
        self.assertFalse(self.got[0][0])
        self.assertEqual(book.asked, [])


class TestOverTheRealFacade(unittest.TestCase):
    """ the default way: a LocalClient on a fake core with the real BBS facade and a real 7plus inbox
    (tests/test_bbs_ui_port.World), the main window's TkUiCollector delivers the query_async answers """

    def setUp(self):
        from core.ui_port import LocalClient
        from gui.guiMain.ui_events_tk import TkUiCollector
        from test_bbs_ui_port import DATA, World
        self.data = DATA
        self.world = World(self)
        self.world.feed()
        self.world.feed(data=b'pending' * 4000, name='karte.png', tag='B', count=1)
        client = LocalClient(self.world.core, role='operator')
        self.col = TkUiCollector(SimpleNamespace(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        self.main = SimpleNamespace(ui_client=client, ui_collector=self.col)
        self.model = am.AttachModel(SimpleNamespace(_root_win=self.main))
        self.dir = tempfile.mkdtemp(prefix='popt_rx_files_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.drain(1)                   # the core round builds the snapshots (bbs_attach_changed)

    def drain(self, rounds=50):
        from test_ui_port_s2_facade import tasker_round
        for _ in range(rounds):
            tasker_round(self.world.core)
            self.col.drain()

    def test_rows_and_download(self):
        self.assertTrue(self.model.local())
        files = self.model.files()
        self.assertEqual([r['file'] for r in files], ['logbook.adi'])
        self.assertEqual((files[0]['sender'], files[0]['size']), ('MD2XYZ', len(self.data)))
        pending = self.model.pending()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]['found'], 1)
        self.assertEqual(pending[0]['missing'], list(range(2, pending[0]['total'] + 1)))
        got = []
        target = os.path.join(self.dir, 'logbook.adi')
        self.model.download(files[0], 'logbook.adi', target, on_done=lambda ok, err: got.append((ok, err)))
        self.drain()
        self.assertEqual(got, [(True, '')])
        with open(target, 'rb') as fh:
            self.assertEqual(fh.read(), self.data)

    def test_name_not_in_the_index(self):
        got = []
        row = self.model.files()[0]
        self.model.download(row, '../secret', os.path.join(self.dir, 'x'), on_done=lambda ok, e: got.append((ok, e)))
        self.drain()
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'x')))

    def test_folder(self):
        got = []
        self.model.folder(got.append)
        self.drain()
        self.assertEqual(got, [self.world.inbox.root])


class TestLocal(unittest.TestCase):

    def test_remote_client_is_not_local(self):
        from core.ui_port.client import UiClient

        class Remote(UiClient):
            origin, role, client_id = 'net', 'admin', 'net1'
        main = SimpleNamespace(ui_client=Remote())
        self.assertFalse(am.AttachModel(SimpleNamespace(_root_win=main)).local())
        self.assertFalse(am.AttachModel(SimpleNamespace()).local())


if __name__ == '__main__':
    unittest.main()
