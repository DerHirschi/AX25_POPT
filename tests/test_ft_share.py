"""
File area (DEV-FileTransfer S5a): ax25/ax25_ft/share_area.py (path escapes: symlinks, '..', case,
Unicode, hidden and partial files) and the CLI module FS (cli/cli_commands/cli_cmd_share.py) with a real
transfer over the FT loopback. Call signs MD<n>xxx, temp dirs only.
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft import share_area as sa
from ax25.ax25_ft.share_area import ShareArea, visible_name
from cli.cli_commands import cli_cmd_share as cs
from ft_loopback import FtLoopback, ft_env


def write(path, data=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(data)


class _Tree(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_share_')
        self.root = os.path.join(self.base, 'ft_share')
        self.secret = os.path.join(self.base, 'secret.txt')
        write(self.secret, b'SECRET')
        write(os.path.join(self.root, 'readme.txt'), b'hello area')
        write(os.path.join(self.root, 'maps', 'jo40.png'), b'P' * 300)
        write(os.path.join(self.root, 'maps', 'deep', 'a.bin'), b'A' * 10)
        write(os.path.join(self.root, '.hidden'), b'h')
        write(os.path.join(self.root, 'half.part'), b'h')
        write(os.path.join(self.root, 'x.popt-part'), b'h')
        write(os.path.join(self.root, 'Upper.TXT'), b'U')
        self.area = ShareArea(self.root)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def names(self, rel=()):
        return [e.name for e in self.area.listdir(rel)]


class TestArea(_Tree):
    def test_listing_hides_hidden_partial(self):
        self.assertEqual(self.names(), ['maps', 'readme.txt', 'Upper.TXT'])
        self.assertEqual(self.names(('maps',)), ['deep', 'jo40.png'])

    def test_missing_root_not_created(self):
        area = ShareArea(os.path.join(self.base, 'nope'))
        self.assertFalse(area.available())
        self.assertIsNone(area.listdir(()))
        self.assertFalse(os.path.exists(os.path.join(self.base, 'nope')))

    def test_dotdot_and_separators(self):
        for bad in ('..', '../secret.txt', 'maps/../../secret.txt', '/etc/passwd', '..\\secret.txt',
                    'maps/jo40.png', 'C:secret.txt', '', ' ', 'readme.txt\x00', 'read\rme.txt'):
            self.assertIsNone(self.area.find_file((), bad), bad)
        self.assertEqual(self.area.cd(('maps',), '..'), ())
        self.assertEqual(self.area.cd((), '..'), ())                    # never above the root
        self.assertIsNone(self.area.cd((), 'maps/deep'))                # one listed name per step
        self.assertIsNone(self.area.cd((), '../ft_share'))

    def test_find_and_cd(self):
        e = self.area.find_file((), 'readme.txt')
        self.assertEqual(e.size, 10)
        self.assertEqual(os.path.realpath(e.path), os.path.realpath(os.path.join(self.root, 'readme.txt')))
        self.assertEqual(self.area.cd((), 'MAPS'), ('maps',))           # case folded, real name kept
        self.assertEqual(self.area.find_file(('maps',), 'JO40.PNG').name, 'jo40.png')
        self.assertIsNone(self.area.find_file((), 'maps'))              # a directory is no file
        self.assertIsNone(self.area.find_file((), '.hidden'))
        self.assertIsNone(self.area.find_file((), 'half.part'))

    def test_case_ambiguous_needs_exact(self):
        write(os.path.join(self.root, 'upper.txt'), b'u')
        if not {'Upper.TXT', 'upper.txt'} <= set(os.listdir(self.root)):
            self.skipTest('case-insensitive file system')
        self.assertEqual(self.area.find_file((), 'Upper.TXT').name, 'Upper.TXT')
        self.assertEqual(self.area.find_file((), 'upper.txt').name, 'upper.txt')
        self.assertIsNone(self.area.find_file((), 'UPPER.txt'))         # two candidates: refused

    def test_unicode(self):
        write(os.path.join(self.root, 'Grüße.txt'), b'g')
        self.assertEqual(self.area.find_file((), 'grüße.TXT').name, 'Grüße.txt')
        decomposed = 'Grüße.txt'                                  # NFD
        self.assertEqual(self.area.find_file((), decomposed).name, 'Grüße.txt')
        self.assertFalse(visible_name('a‮b.txt'))                  # bidi control
        self.assertFalse(visible_name('a​b'))                      # zero width (format char)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_symlinks_never_followed(self):
        try:
            os.symlink(self.secret, os.path.join(self.root, 'link.txt'))
            os.symlink(self.base, os.path.join(self.root, 'up'))
            os.symlink(os.path.join(self.root, 'readme.txt'), os.path.join(self.root, 'inner.txt'))
        except (OSError, NotImplementedError):
            self.skipTest('symlinks not allowed')
        self.assertNotIn('link.txt', self.names())
        self.assertNotIn('up', self.names())
        self.assertNotIn('inner.txt', self.names())                     # also links inside the area
        self.assertIsNone(self.area.find_file((), 'link.txt'))
        self.assertIsNone(self.area.cd((), 'up'))

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_symlinked_root_refused(self):
        link = os.path.join(self.base, 'rootlink')
        try:
            os.symlink(self.root, link)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks not allowed')
        self.assertFalse(ShareArea(link).available())

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'no fifos')
    def test_special_files_hidden(self):
        os.mkfifo(os.path.join(self.root, 'pipe'))
        self.assertNotIn('pipe', self.names())
        self.assertIsNone(self.area.find_file((), 'pipe'))

    def test_depth_limit(self):
        rel = ()
        path = self.root
        for i in range(sa.MAX_DEPTH + 2):
            path = os.path.join(path, f"d{i}")
            os.makedirs(path)
        for i in range(sa.MAX_DEPTH + 2):
            nxt = self.area.cd(rel, f"d{i}")
            if nxt is None:
                break
            rel = nxt
        self.assertEqual(len(rel), sa.MAX_DEPTH)

    def test_new_files(self):
        old = time.time() - 30 * 86400
        os.utime(os.path.join(self.root, 'readme.txt'), (old, old))
        found = [(rel, e.name) for rel, e in self.area.new_files(7)]
        self.assertIn((('maps',), 'jo40.png'), found)
        self.assertIn((('maps', 'deep'), 'a.bin'), found)
        self.assertNotIn(((), 'readme.txt'), found)
        self.assertNotIn(((), 'half.part'), found)


# -- CLI module with a fake CLI main object
class FakeCli:
    cli_name = 'NODE'
    cli_encoding = ('UTF-8', 'ignore')
    cli_lang = 0

    def __init__(self, conn, didadit=False):
        self.connection = conn
        self.popt_handler = None
        self.userDB = None
        self.userDB_ent = None
        self.parameter = []
        self.raw_input = b''
        self.state_index = 1
        self.stat_identifier = type('Sid', (), {'didadit': didadit})()
        self.cmds = []

    def change_cli_state(self, state):
        self.state_index = state

    def set_parameter(self, val):
        self.parameter = val

    def help_page(self, name, sub='', fallback_en=True):
        return ''

    def get_ts_prompt(self):
        return '\rMD2RX>'

    def set_input(self, data):
        self.cmds.append(data)

    def exec_cmd(self):
        return ' MH-LIST\r'


class TestCli(_Tree):
    def setUp(self):
        super().setUp()
        cs._gets.clear()
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)

    def make(self, didadit=False, **cfg):
        self.env = ft_env(self.dl, share_enabled=True, **cfg)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        self.lb = FtLoopback(pac_len=128)
        # the file area answers on the RX side (MD2RX), the caller MD1TX fetches
        self.cli = FakeCli(self.lb.rx, didadit)
        self.mod = cs.CliCmdShare(self.cli, area=ShareArea(self.root))
        return self.mod

    def fs(self, *args):
        self.cli.parameter = [a.encode() for a in args]
        return self.mod.cmd_fs()

    def line(self, text):
        self.cli.raw_input = text.encode() + b'\r'
        return self.mod.share_state()

    def test_disabled(self):
        self.env = ft_env(self.dl)          # share_enabled False (default)
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        mod = cs.CliCmdShare(FakeCli(FtLoopback().rx), area=ShareArea(self.root))
        mod._cliMain.parameter = []
        self.assertIn('not enabled', mod.cmd_fs())
        self.assertEqual(mod._cliMain.state_index, 1)

    def test_mode_dir_cd_info(self):
        self.make()
        out = self.fs()
        self.assertEqual(self.cli.state_index, cs.CliCmdShare.STATE_ID)
        self.assertTrue(out.endswith('FS:/>'))
        out = self.line('DIR')
        self.assertIn('readme.txt', out)
        self.assertIn('<DIR>', out)
        self.assertNotIn('.hidden', out)
        out = self.line('CD maps')
        self.assertTrue(out.endswith('FS:/maps>'))
        self.assertIn('jo40.png', self.line('dir'))
        self.assertIn('300 bytes', self.line('INFO jo40.png'))
        self.assertIn('No such directory', self.line('CD ../..'))
        self.assertIn('No such file', self.line('INFO ../readme.txt'))
        self.assertIn('MH-LIST', self.line('//MH'))
        self.assertEqual(self.cli.cmds, [b'//MH\r'])
        out = self.line('QUIT')
        self.assertEqual(self.cli.state_index, 1)
        self.assertTrue(out.endswith('MD2RX>'))

    def test_one_shot(self):
        self.make()
        self.assertIn('readme.txt', self.fs('DIR'))
        self.assertEqual(self.cli.state_index, 1)
        self.assertIn('Unknown command', self.fs('RM', 'x'))

    def test_get_transfers_file(self):
        self.make()
        out = self.fs('GET', 'readme.txt')
        self.assertIn('AutoBin', out)
        self.assertEqual(len(self.lb.rx.ft_queue), 1)
        self.assertTrue(self.lb.rx.ft_queue[0].wait_loaded(10))     # load_async: the file is read in a thread
        # the caller MD1TX receives (its auto detection), into its download dir
        lb = self.lb
        lb.tx, lb.rx = lb.rx, lb.tx                 # pump with the area side as sender
        self.assertTrue(lb.run())
        got = os.listdir(self.dl)
        self.assertEqual([n.lower() for n in got], ['readme.txt'])      # AutoBIN sends the name upper case
        with open(os.path.join(self.dl, got[0]), 'rb') as fh:
            self.assertEqual(fh.read(), b'hello area')

    def test_get_didadit_when_peer_has_d(self):
        self.make(didadit=True)
        self.assertIn('DIDADIT', self.fs('GET', 'readme.txt'))
        self.assertEqual(self.lb.rx.ft_queue[0].param_protocol, 'DIDADIT')

    def test_get_protocol_commands(self):
        self.make()
        for cmd, proto in (('YGET', 'Yapp'), ('RPRG', 'AutoBin'), ('DGET', 'DIDADIT')):
            self.lb.rx.ft_queue = []
            self.assertIn(proto, self.fs(cmd, 'readme.txt'))
            self.assertEqual(self.lb.rx.ft_queue[0].param_protocol, proto)

    def test_limits(self):
        self.make(share_max_file_kb=0, share_gets_per_hour=2)
        self.fs('GET', 'readme.txt')
        self.assertIn('transfer is running', self.fs('GET', 'readme.txt'))
        self.lb.rx.ft_queue = []
        self.fs('GET', 'readme.txt')
        self.lb.rx.ft_queue = []
        self.assertIn('Limit reached', self.fs('GET', 'readme.txt'))
        self.assertEqual(self.lb.rx.ft_queue, [])

    def test_size_limit(self):
        write(os.path.join(self.root, 'big.bin'), b'B' * 3000)
        self.make(share_max_file_kb=2)
        self.assertIn('too large', self.fs('GET', 'big.bin'))
        self.assertEqual(self.lb.rx.ft_queue, [])

    def test_get_escape_refused(self):
        self.make()
        for bad in ('../secret.txt', '/etc/passwd', 'maps/../../secret.txt', '.hidden'):
            self.assertIn('No such file', self.fs('GET', *bad.split(' ')))
        self.assertEqual(self.lb.rx.ft_queue, [])

    def test_area_switched_off_in_mode(self):
        self.make()
        self.fs()
        with ft_env(self.dl, share_enabled=False):     # nested: the sysop switched the area off
            out = self.line('DIR')
        self.assertIn('not enabled', out)
        self.assertEqual(self.cli.state_index, 1)


class TestReviewR19e(_Tree):
    """ FT-S6 TOCTOU, FT-S7 read limit, FT-S9 rx_dir in the area, NITs """

    def setUp(self):
        super().setUp()
        self.outside = os.path.join(self.base, 'outside')
        write(os.path.join(self.outside, 'readme.txt'), b'OUTSIDE')
        write(os.path.join(self.outside, 'jo40.png'), b'OUTSIDE')

    def read_entry(self, rel, entry):
        with self.area.open_entry(rel, entry) as fh:
            return fh.read()

    def test_open_listed_file(self):
        e = self.area.find_file(('maps',), 'jo40.png')
        self.assertEqual(self.read_entry(('maps',), e), b'P' * 300)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_file_swapped_for_symlink(self):
        e = self.area.find_file((), 'readme.txt')
        path = os.path.join(self.root, 'readme.txt')
        os.remove(path)
        try:
            os.symlink(self.secret, path)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks not allowed')
        with self.assertRaises(OSError):
            self.read_entry((), e)

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_directory_swapped_for_symlink(self):
        e = self.area.find_file(('maps',), 'jo40.png')
        shutil.rmtree(os.path.join(self.root, 'maps'))
        try:
            os.symlink(self.outside, os.path.join(self.root, 'maps'))
        except (OSError, NotImplementedError):
            self.skipTest('symlinks not allowed')
        with self.assertRaises(OSError):
            self.read_entry(('maps',), e)

    def test_file_replaced_by_another(self):
        e = self.area.find_file((), 'readme.txt')
        path = os.path.join(self.root, 'readme.txt')
        new = os.path.join(self.root, 'new.tmp')
        write(new, b'other content')            # created while the old one exists: another inode
        os.replace(new, path)
        with self.assertRaises(OSError):
            self.read_entry((), e)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'no fifos')
    def test_fifo_swapped_does_not_block(self):
        e = self.area.find_file((), 'readme.txt')
        path = os.path.join(self.root, 'readme.txt')
        os.remove(path)
        os.mkfifo(path)
        with self.assertRaises(OSError):
            self.read_entry((), e)

    def test_opener_in_file_transport_and_limit(self):
        from ax25.ax25_ft.ax25FileTransfer import FileTransport
        e = self.area.find_file(('maps',), 'jo40.png')
        opener = sa.ShareOpener(self.area, ('maps',), e)
        data, crc, err, mtime = FileTransport._read_opened(opener, 1000)
        self.assertEqual((data, err), (b'P' * 300, ''))
        self.assertIsNotNone(mtime)
        data, crc, err, mtime = FileTransport._read_opened(opener, 100)
        self.assertEqual(data, b'')
        self.assertIn('larger', err)
        # the file grew after the listing: the read stops at the limit
        with open(e.path, 'ab') as fh:
            fh.write(b'G' * 5000)
        data, crc, err, mtime = FileTransport._read_opened(opener, 1000)
        self.assertEqual(data, b'')

    @unittest.skipUnless(hasattr(os, 'link'), 'no hard links')
    def test_hard_link_not_offered(self):
        target = os.path.join(self.outside, 'readme.txt')
        try:
            os.link(target, os.path.join(self.root, 'hl.txt'))
        except (OSError, NotImplementedError):
            self.skipTest('hard links not allowed')
        self.assertIsNone(self.area.find_file((), 'hl.txt'))
        self.assertNotIn('hl.txt', [e.name for e in self.area.listdir(())])

    def test_read_never_beyond_limit(self):
        from ax25.ax25_ft.ax25FileTransfer import FileTransport
        e = self.area.find_file(('maps',), 'jo40.png')
        reads = []

        class Fh:
            def __init__(self, fh):
                self.fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.fh.close()

            def fileno(self):
                return self.fh.fileno()

            def read(self, n):
                reads.append(n)
                return self.fh.read(n)

        opener = mock.Mock(open=lambda: Fh(self.area.open_entry(('maps',), e)))
        FileTransport._read_opened(opener, 100)
        self.assertLessEqual(sum(reads), 101)

    def test_share_max_never_unlimited(self):
        from cfg.ft_cfg import normalize_ft_cfg, SHARE_MAX_KB
        self.assertEqual(normalize_ft_cfg({'share_max_file_kb': 0})['share_max_file_kb'], SHARE_MAX_KB)
        self.assertEqual(normalize_ft_cfg({'share_max_file_kb': SHARE_MAX_KB + 1})['share_max_file_kb'], 1024)
        self.assertEqual(normalize_ft_cfg({'share_max_file_kb': 5})['share_max_file_kb'], 5)

    def test_rx_dir_inside_area_refused(self):
        from unittest import mock
        from ax25.ax25_ft import ft_rx_guard as guard
        with mock.patch.object(guard, 'SHARE_ROOT', self.root):
            self.assertEqual(guard.rx_root({'rx_dir': os.path.join(self.root, 'in')}), '')
            self.assertEqual(guard.rx_root({'rx_dir': self.root}), '')
            ok = guard.rx_root({'rx_dir': os.path.join(self.base, 'dl2')})
            self.assertEqual(ok, os.path.realpath(os.path.join(self.base, 'dl2')))

    def test_gets_forgotten_after_an_hour(self):
        cs._gets.clear()
        cs._gets['MD5OLD'] = [time.time() - 4000]
        dl = os.path.join(self.base, 'dl')
        os.makedirs(dl)
        with ft_env(dl, share_enabled=True):
            lb = FtLoopback()
            mod = cs.CliCmdShare(FakeCli(lb.rx), area=ShareArea(self.root))
            mod._cliMain.parameter = [b'GET', b'readme.txt']
            self.assertIn('Sending', mod.cmd_fs())
            lb.rx.ft_queue[0].wait_loaded(10)
        self.assertNotIn('MD5OLD', cs._gets)


if __name__ == '__main__':
    unittest.main()
