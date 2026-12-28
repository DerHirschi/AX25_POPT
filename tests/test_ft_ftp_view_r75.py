"""PRIO 145 (doc/protokolle/ftp_ipoax25.md §4, §5): the FTP tree is a view - no way out of /, PRIVAT/ only of the
own base call, UPLOAD/ only with the switch, anonymous sees only the file area; and the hourly budgets."""
import os
import shutil
import tempfile
import unittest

from ax25.ax25_ft.ftp.ftp_limits import Budget
from ax25.ax25_ft.ftp.ftp_view import FtpView

CFG = dict(share_enabled=True, share_private_enabled=True, share_upload_enabled=True)


def _write(path, data=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(data)


class Tree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_ftp_view_')
        self.share = os.path.join(self.tmp, 'share')
        self.priv = os.path.join(self.tmp, 'priv')
        self.upl = os.path.join(self.tmp, 'upl')
        self.outside = os.path.join(self.tmp, 'secret.txt')
        _write(self.outside, b'outside')
        _write(os.path.join(self.share, 'a.txt'), b'hello')
        _write(os.path.join(self.share, 'docs', 'b.txt'), b'bb')
        _write(os.path.join(self.share, 'docs', 'deep', 'c.txt'), b'c')
        _write(os.path.join(self.priv, 'MD1ABC', 'mine.txt'), b'mine')
        _write(os.path.join(self.priv, 'MD2DEF', 'other.txt'), b'other')
        _write(os.path.join(self.upl, 'MD1ABC', 'up.txt'), b'up')
        os.makedirs(self.upl + '/MD2DEF')
        _write(os.path.join(self.upl, 'MD2DEF', 'theirs.txt'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def view(self, call='MD1ABC', **cfg):
        return FtpView(call, dict(CFG, **cfg), share_root=self.share, private_root=self.priv, upload_root=self.upl)

    @staticmethod
    def names(entries):
        return [e.name for e in entries or []]


class TestPublic(Tree):
    def test_root_listing(self):
        self.assertEqual(self.names(self.view().listing('')), ['PRIVAT', 'UPLOAD', 'docs', 'a.txt'])

    def test_cwd_and_pwd(self):
        v = self.view()
        self.assertTrue(v.cwd('docs'))
        self.assertEqual(v.pwd(), '/docs')
        self.assertTrue(v.cwd('deep'))
        self.assertEqual(v.pwd(), '/docs/deep')
        self.assertTrue(v.cwd('..'))
        self.assertEqual(v.pwd(), '/docs')
        self.assertTrue(v.cwd('/'))
        self.assertEqual(v.pwd(), '/')

    def test_file_by_relative_and_absolute_path(self):
        v = self.view()
        self.assertEqual(v.file('docs/b.txt').entry.size, 2)
        v.cwd('docs')
        self.assertEqual(v.file('b.txt').path, '/docs/b.txt')
        self.assertEqual(v.file('/a.txt').path, '/a.txt')
        self.assertIsNone(v.file('a.txt'), 'relative to /docs')

    def test_no_way_out(self):
        v = self.view()
        for path in ('..', '../..', '/../', '../secret.txt', '/../../secret.txt', 'docs/../../secret.txt',
                     '..\\secret.txt', '%2e%2e/secret.txt', '/etc/passwd', self.outside, 'docs/\x00',
                     'a.txt\r\nDELE x'):
            with self.subTest(path=path):
                found = v.file(path)
                self.assertTrue(found is None or os.path.dirname(found.entry.path).startswith(self.share))
        v.cwd('..')
        self.assertEqual(v.pwd(), '/', '.. at / stays at /')
        self.assertFalse(v.cwd('../../..' + self.tmp))

    def test_links_never_offered(self):
        os.symlink(self.outside, os.path.join(self.share, 'link.txt'))
        os.symlink(self.tmp, os.path.join(self.share, 'linkdir'))
        os.link(self.outside, os.path.join(self.share, 'hard.txt'))
        v = self.view()
        self.assertNotIn('link.txt', self.names(v.listing('')))
        self.assertNotIn('linkdir', self.names(v.listing('')))
        self.assertNotIn('hard.txt', self.names(v.listing('')))
        self.assertIsNone(v.file('link.txt'))
        self.assertIsNone(v.file('hard.txt'))
        self.assertFalse(v.cwd('linkdir'))

    def test_hidden_and_partial_names(self):
        _write(os.path.join(self.share, '.hidden'))
        _write(os.path.join(self.share, 'x.popt-part'))
        v = self.view()
        self.assertEqual(self.names(v.listing('')), ['PRIVAT', 'UPLOAD', 'docs', 'a.txt'])
        self.assertIsNone(v.file('.hidden'))

    def test_list_of_a_single_file(self):
        self.assertEqual(self.names(self.view().listing('a.txt')), ['a.txt'])

    def test_missing_dir(self):
        self.assertIsNone(self.view().listing('nope'))
        self.assertFalse(self.view().cwd('nope'))


class TestPrivate(Tree):
    def test_own_folder_only(self):
        v = self.view()
        self.assertEqual(self.names(v.listing('PRIVAT')), ['mine.txt'])
        self.assertIsNotNone(v.file('/PRIVAT/mine.txt'))
        self.assertIsNone(v.file('/PRIVAT/other.txt'))
        self.assertIsNone(v.file('/PRIVAT/../PRIVAT/MD2DEF/other.txt'))

    def test_ssid_is_the_base_call(self):
        self.assertEqual(self.names(self.view('MD1ABC-5').listing('PRIVAT')), ['mine.txt'])

    def test_no_sub_folders_below(self):
        v = self.view()
        self.assertFalse(v.cwd('PRIVAT/x'))
        self.assertIsNone(v.file('PRIVAT/../../secret.txt'))

    def test_public_names_never_below_privat(self):
        """ 'docs' is a public folder: /PRIVAT/docs must not become a position of the tree """
        v = self.view()
        self.assertFalse(v.cwd('/PRIVAT/docs'))
        self.assertEqual(v.pwd(), '/')
        self.assertIsNone(v.file('/PRIVAT/docs/b.txt'))
        self.assertIsNone(v.listing('/UPLOAD/docs'))

    def test_switch_off(self):
        v = self.view(share_private_enabled=False)
        self.assertNotIn('PRIVAT', self.names(v.listing('')))
        self.assertIsNone(v.file('/PRIVAT/mine.txt'))

    def test_empty_folder_not_shown(self):
        v = self.view('MD3GHI')
        self.assertNotIn('PRIVAT', self.names(v.listing('')))

    def test_anonymous_never(self):
        v = self.view('')
        self.assertEqual(self.names(v.listing('')), ['docs', 'a.txt'])
        self.assertIsNone(v.file('/PRIVAT/mine.txt'))
        self.assertIsNone(v.file('/UPLOAD/up.txt'))
        self.assertEqual(v.store_name('/UPLOAD/new.txt'), '')

    def test_real_folder_named_privat_is_hidden(self):
        _write(os.path.join(self.share, 'PRIVAT', 'public.txt'))
        v = self.view()
        self.assertEqual(self.names(v.listing('PRIVAT')), ['mine.txt'])
        self.assertEqual(self.names(self.view('').listing('PRIVAT')), ['public.txt'], 'anonymous: the real one')


class TestUpload(Tree):
    def test_own_uploads(self):
        v = self.view()
        self.assertEqual(self.names(v.listing('UPLOAD')), ['up.txt'])
        self.assertIsNone(v.file('UPLOAD/theirs.txt'))

    def test_store_name_only_in_upload(self):
        v = self.view()
        self.assertEqual(v.store_name('/UPLOAD/new.txt'), 'new.txt')
        self.assertEqual(v.store_name('new.txt'), '')
        v.cwd('UPLOAD')
        self.assertEqual(v.store_name('new.txt'), 'new.txt')
        for bad in ('../new.txt', '.hidden', 'x.popt-part', 'a/b', ''):
            with self.subTest(bad=bad):
                self.assertEqual(v.store_name(bad), '')

    def test_upload_switch_off(self):
        v = self.view(share_upload_enabled=False)
        self.assertNotIn('UPLOAD', self.names(v.listing('')))
        self.assertEqual(v.store_name('/UPLOAD/new.txt'), '')

    def test_folder_not_made_yet_is_empty(self):
        self.assertEqual(self.view('MD3GHI').listing('UPLOAD'), [])

    def test_refresh_after_switch_off(self):
        v = self.view()
        v.cwd('UPLOAD')
        v._cfg['share_upload_enabled'] = False
        v.refresh()
        self.assertEqual(v.pwd(), '/')


class TestLarge(Tree):
    """ PRIO 147: a folder far bigger than a test station has (5000 pseudo files) """

    def test_big_folder_cut_and_quick(self):
        import time
        big = os.path.join(self.share, 'big')
        os.makedirs(big)
        for n in range(5000):
            open(os.path.join(big, f'f{n:05d}.txt'), 'wb').close()
        v = self.view()
        t0 = time.monotonic()
        entries = v.listing('big')
        self.assertLess(time.monotonic() - t0, 5.0)
        from ax25.ax25_ft.share_area import MAX_ENTRIES
        self.assertEqual(len(entries), MAX_ENTRIES)
        self.assertIsNotNone(v.file('big/' + entries[0].name))


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class TestBudget(unittest.TestCase):
    CFG = dict(ftp_call_kb_per_hour=10, ftp_anon_kb_per_hour=4, ftp_total_kb_per_hour=12, share_gets_per_hour=2)

    def setUp(self):
        self.clock = Clock()
        self.b = Budget(self.clock)

    def test_call_budget(self):
        self.assertEqual(self.b.room(self.CFG, 'MD1ABC'), 10 * 1024)
        self.b.spend('MD1ABC', 6 * 1024)
        self.assertEqual(self.b.room(self.CFG, 'MD1ABC'), 4 * 1024)
        self.assertEqual(self.b.room(self.CFG, 'MD2DEF'), 6 * 1024, 'the total budget holds for all')

    def test_anonymous_one_budget(self):
        self.b.spend('', 3 * 1024)
        self.assertEqual(self.b.room(self.CFG, ''), 1024)

    def test_window_slides(self):
        self.b.spend('MD1ABC', 10 * 1024)
        self.assertEqual(self.b.room(self.CFG, 'MD1ABC'), 0)
        self.clock.t += 3601
        self.assertEqual(self.b.room(self.CFG, 'MD1ABC'), 10 * 1024)

    def test_fetches_per_hour(self):
        self.assertTrue(self.b.fetch_ok(self.CFG, 'MD1ABC'))
        self.assertTrue(self.b.fetch_ok(self.CFG, 'MD1ABC'))
        self.assertFalse(self.b.fetch_ok(self.CFG, 'MD1ABC'))
        self.assertTrue(self.b.fetch_ok(self.CFG, 'anon:192.0.2.7'))
        self.clock.t += 3601
        self.assertTrue(self.b.fetch_ok(self.CFG, 'MD1ABC'))

    def test_refund_never_outlives_its_booking(self):
        self.b.spend('MD1ABC', 8 * 1024)
        self.clock.t += 3000
        self.b.refund('MD1ABC', 6 * 1024)
        self.assertEqual(self.b.used('MD1ABC'), 2 * 1024)
        self.clock.t += 700         # the booking left the window
        self.assertEqual(self.b.room(self.CFG, 'MD1ABC'), 10 * 1024, 'never more than the budget')

    def test_never_negative(self):
        self.b.spend('MD1ABC', 50 * 1024)
        self.assertEqual(self.b.room(self.CFG, 'MD1ABC'), 0)


if __name__ == '__main__':
    unittest.main()
