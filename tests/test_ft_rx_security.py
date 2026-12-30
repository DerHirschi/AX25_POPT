import cli  # noqa: F401  (import order: avoids circular imports)
"""
Safe file reception (DEV-FileTransfer S1, KOORDINATION>FILETRANSFER-2; PLAN_DATEI.md R-S1/R-S3):
file name sanitizer, realpath check, '.part' + rename without overwriting, size limit,
accept policy. One test per way out of the target directory. Calls are invented (MD<n>xxx).
"""
import errno
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import ax25.ax25_ft.ft_rx_guard as guard
from ax25.ax25_ft.ft_rx_guard import sanitize_filename, RxFile, decide_rx, rx_root, peer_calls, cleanup_parts
from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from fnc.crc_fnc import get_crc
from ft_loopback import FtLoopback, ft_env, tree_files, yapp_raw_send, yapp_raw_send_batch, autobin_raw_send

DATA = bytes(range(256)) * 3


class TestSanitizeFilename(unittest.TestCase):
    def test_unix_traversal(self):
        self.assertEqual(sanitize_filename('../x'), 'x')
        self.assertEqual(sanitize_filename('../../etc/passwd'), 'passwd')
        self.assertEqual(sanitize_filename('/etc/passwd'), 'passwd')

    def test_windows_separators_and_drive(self):
        self.assertEqual(sanitize_filename('..\\x'), 'x')
        self.assertEqual(sanitize_filename('..\\..\\x.exe'), 'x.exe')
        self.assertEqual(sanitize_filename('C:\\x'), 'x')
        self.assertEqual(sanitize_filename('C:x'), 'x')
        self.assertEqual(sanitize_filename('\\\\server\\share\\x'), 'x')

    def test_dot_names_and_empty(self):
        for name in ('..', '.', '...', '', '   ', '. .', '/', '\\', '___'):
            self.assertEqual(sanitize_filename(name), '', repr(name))
        self.assertEqual(sanitize_filename('.hidden'), 'hidden')
        self.assertEqual(sanitize_filename('name. '), 'name')       # Windows drops trailing dots/blanks

    def test_control_and_bad_chars(self):
        self.assertEqual(sanitize_filename('a\x00b\x1bc\x7fd'), 'abcd')
        self.assertEqual(sanitize_filename('a\rb\nc.txt'), 'abc.txt')
        self.assertEqual(sanitize_filename('a<b>c|d?e*f"g.txt'), 'a_b_c_d_e_f_g.txt')

    def test_windows_reserved_names(self):
        for name in ('CON', 'con.txt', 'NUL', 'nul.tar.gz', 'COM1', 'lpt9.doc', 'AUX', 'PRN.x'):
            got = sanitize_filename(name)
            self.assertTrue(got.startswith('_'), (name, got))
        self.assertEqual(sanitize_filename('console.txt'), 'console.txt')

    def test_unicode(self):
        # fullwidth dots/solidus become '..' and '/' under NFKC -> no way out
        self.assertEqual(sanitize_filename('\uff0e\uff0e\uff0fx'), 'x')
        # right-to-left override (shows 'exe.txt' reversed) and zero width chars are dropped
        self.assertEqual(sanitize_filename('abc\u202etxt.exe'), 'abctxt.exe')
        self.assertEqual(sanitize_filename('a\u200bb'), 'ab')
        self.assertEqual(sanitize_filename('Bücher.txt'), 'Bücher.txt')
        self.assertEqual(sanitize_filename(b'caf\xc3\xa9.txt'), 'café.txt')
        # not UTF-8, no byte 0x80-0x9F: Latin-1 as in the protocols (R44 decode_peer_name; before: '_')
        self.assertEqual(sanitize_filename(b'bad\xff.txt'), 'bad\xff.txt')
        self.assertEqual(sanitize_filename(b'bad\x81.txt'), 'bad\xfc.txt')        # CP437 'ü'

    def test_too_long(self):
        got = sanitize_filename('a' * 300 + '.txt')
        self.assertLessEqual(len(got.encode('utf-8')), guard.MAX_NAME_BYTES)
        self.assertTrue(got.endswith('.txt'))

    def test_too_long_utf8(self):
        # R17 NIT-1: 100 emojis are 400 bytes UTF-8 -> cut in bytes, on a character boundary
        got = sanitize_filename('\U0001F600' * 100 + '.txt')
        self.assertLessEqual(len(got.encode('utf-8')), guard.MAX_NAME_BYTES)
        self.assertTrue(got.endswith('.txt'))
        self.assertEqual(got.encode('utf-8').decode('utf-8'), got)
        # with '_999' and '.part' it still fits NAME_MAX (255 bytes on ext4)
        self.assertLessEqual(len(got.encode('utf-8')) + len('_999') + len(guard.PART_EXT), 255)

    def test_slash_lookalikes(self):
        # R17 NIT-5: no path separators anywhere, but they fake a path in display and log
        self.assertEqual(sanitize_filename('a\u2215b\u2044c\u29f8d'), 'a_b_c_d')

    def test_part_extension_is_not_kept(self):
        self.assertEqual(sanitize_filename('x.part'), 'x_part')
        # a peer cannot create a file that looks like PoPT's own partial file (R17b F-S1)
        self.assertEqual(sanitize_filename('x' + guard.PART_EXT), 'x_' + guard.PART_EXT[1:])
        self.assertEqual(sanitize_filename('X' + guard.PART_EXT.upper()), 'X_' + guard.PART_EXT[1:].upper())


class _DirBase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_sec_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.cfg = normalize_ft_cfg(dict(rx_dir=self.dl, rx_policy='always', rx_min_free_mb=0))

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def rx(self, name, data=DATA, size=None):
        f = RxFile(self.cfg, name, len(data) if size is None else size)
        self.assertEqual(f.open(), '')
        self.assertTrue(f.write(data))
        return f


class TestRxFile(_DirBase):
    def test_part_then_rename(self):
        f = RxFile(self.cfg, 'a.bin', len(DATA))
        self.assertEqual(f.open(), '')
        self.assertEqual(os.listdir(self.dl), ['a.bin.popt-part'])
        f.write(DATA)
        self.assertEqual(f.finalize(), os.path.join(os.path.realpath(self.dl), 'a.bin'))
        self.assertEqual(os.listdir(self.dl), ['a.bin'])

    def test_existing_file_never_overwritten(self):
        with open(os.path.join(self.dl, 'a.bin'), 'wb') as fh:
            fh.write(b'old')
        f = self.rx('a.bin')
        f.finalize()
        self.assertEqual(sorted(os.listdir(self.dl)), ['a.bin', 'a_1.bin'])
        with open(os.path.join(self.dl, 'a.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), b'old')

    def test_file_created_during_transfer_not_overwritten(self):
        f = self.rx('a.bin')
        with open(os.path.join(self.dl, 'a.bin'), 'wb') as fh:
            fh.write(b'other')
        self.assertTrue(f.finalize().endswith('a_1.bin'))
        with open(os.path.join(self.dl, 'a.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), b'other')

    def test_leftover_part_not_reused(self):
        with open(os.path.join(self.dl, 'a.bin.popt-part'), 'wb') as fh:
            fh.write(b'half')
        self.rx('a.bin').finalize()
        self.assertEqual(sorted(os.listdir(self.dl)), ['a.bin.popt-part', 'a_1.bin'])

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_symlink_in_target_dir_not_followed(self):
        outside = os.path.join(self.base, 'outside.txt')
        with open(outside, 'wb') as fh:
            fh.write(b'keep')
        os.symlink(outside, os.path.join(self.dl, 'link.txt'))
        os.symlink(outside + '.missing', os.path.join(self.dl, 'dangling.txt'))
        self.rx('link.txt').finalize()
        self.rx('dangling.txt').finalize()
        with open(outside, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')
        self.assertFalse(os.path.exists(outside + '.missing'))
        self.assertIn('link_1.txt', os.listdir(self.dl))
        self.assertIn('dangling_1.txt', os.listdir(self.dl))

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_symlinked_part_name_not_followed(self):
        outside = os.path.join(self.base, 'outside.txt')
        with open(outside, 'wb') as fh:
            fh.write(b'keep')
        os.symlink(outside, os.path.join(self.dl, 'p.txt.popt-part'))
        self.rx('p.txt').finalize()
        with open(outside, 'rb') as fh:
            self.assertEqual(fh.read(), b'keep')

    def test_more_data_than_announced_refused(self):
        f = RxFile(self.cfg, 'a.bin', 10)
        f.open()
        self.assertTrue(f.write(b'0123456789'))
        self.assertFalse(f.write(b'x'))
        self.assertEqual(f.received, 10)
        f.close()

    def test_incomplete_stays_part(self):
        f = RxFile(self.cfg, 'a.bin', 100)
        f.open()
        f.write(b'half')
        self.assertEqual(f.finalize(), '')
        self.assertEqual(os.listdir(self.dl), ['a.bin.popt-part'])

    def test_size_limit(self):
        cfg = dict(self.cfg, rx_max_size_kb=1)
        self.assertEqual(RxFile(cfg, 'a', 1025).open(), guard.REASON_SIZE)
        f = RxFile(cfg, 'a', None)          # size unknown: limit while writing
        self.assertEqual(f.open(), '')
        self.assertTrue(f.write(b'x' * 1024))
        self.assertFalse(f.write(b'x'))
        f.close()

    def test_size_zero_means_zero_bytes(self):
        # R17 SOLL-1: an announced 0 is an empty file, not 'unknown'
        f = RxFile(self.cfg, 'zero.bin', 0)
        self.assertEqual(f.open(), '')
        self.assertFalse(f.write(b'x'))
        self.assertTrue(f.finalize().endswith('zero.bin'))
        self.assertEqual(os.path.getsize(os.path.join(self.dl, 'zero.bin')), 0)

    def test_min_free_floor_always_applies(self):
        # R17 SOLL-1: rx_min_free_mb=0 does not switch the check off, and writing checks again
        cfg = dict(self.cfg, rx_min_free_mb=0, rx_max_size_kb=0)
        floor = guard.MIN_FREE_FLOOR_MB * 1024 * 1024
        with mock.patch.object(guard.shutil, 'disk_usage', return_value=mock.Mock(free=floor - 1)):
            self.assertEqual(RxFile(cfg, 'a', None).open(), guard.REASON_SPACE)
        free = [floor + 200 * 1024]
        with mock.patch.object(guard.shutil, 'disk_usage', side_effect=lambda p: mock.Mock(free=free[0])):
            f = RxFile(cfg, 'b', None)
            self.assertEqual(f.open(), '')
            self.assertTrue(f.write(b'x' * guard.FREE_CHECK_STEP))
            free[0] = floor                 # the disk filled up meanwhile
            self.assertFalse(f.write(b'x' * guard.FREE_CHECK_STEP))
            f.close()

    def test_rename_without_hard_links(self):
        # R17 SOLL-6/NIT-2: no hard links (FAT, some shares) -> exclusive placeholder, never overwrites
        eperm = OSError(errno.EPERM, 'no links')
        with mock.patch.object(guard.os, 'link', side_effect=eperm):
            f = self.rx('a.bin')
            self.assertTrue(f.finalize().endswith('a.bin'))
            with open(os.path.join(self.dl, 'a.bin'), 'rb') as fh:
                self.assertEqual(fh.read(), DATA)
            f2 = self.rx('a.bin', b'other')
            with open(os.path.join(self.dl, 'a.bin'), 'wb') as fh:     # appears while receiving
                fh.write(b'mine')
            self.assertTrue(f2.finalize().endswith('a_1.bin'))
        with open(os.path.join(self.dl, 'a.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), b'mine')
        self.assertEqual(sorted(os.listdir(self.dl)), ['a.bin', 'a_1.bin'])

    def test_collisions_do_not_lock_out(self):
        # R17 SOLL-3: all '_1'.. '_999' taken -> a random unique name, no 'Cannot store file'
        real = os.path.lexists
        taken = {os.path.join(self.dl, 'x.bin')} | {os.path.join(self.dl, f'x_{n}.bin')
                                                    for n in range(1, guard.MAX_COLLISIONS + 1)}
        with mock.patch.object(guard.os.path, 'lexists', side_effect=lambda p: p in taken or real(p)):
            f = RxFile(self.cfg, 'x.bin', 3)
            self.assertEqual(f.open(), '')
        self.assertRegex(f.name, r'^x_[0-9a-f]{8}\.bin$')
        f.close()

    def test_free_space(self):
        cfg = dict(self.cfg, rx_min_free_mb=50, rx_max_size_kb=0)
        with mock.patch.object(guard.shutil, 'disk_usage', return_value=mock.Mock(free=60 * 1024 * 1024)):
            f = RxFile(cfg, 'a', 5 * 1024 * 1024)
            self.assertEqual(f.open(), '')
            f.close()
            self.assertEqual(RxFile(cfg, 'b', 20 * 1024 * 1024).open(), guard.REASON_SPACE)

    def test_bad_name_gets_fallback(self):
        f = self.rx('..')
        f.close()
        self.assertTrue(f.name.startswith('ft_') and f.name.endswith('.dat'), f.name)

    def test_rx_dir_default_is_ft_downloads(self):
        with mock.patch.object(guard, 'CFG_ft_downloads', self.dl + '/'):
            self.assertEqual(rx_root(dict(self.cfg, rx_dir='')), os.path.realpath(self.dl))

    def test_reasons_do_not_start_with_r(self):
        """ a YAPP NR text starting with 'R' is decoded as Resume by the peer """
        for reason in (guard.REASON_DENIED, guard.REASON_SIZE, guard.REASON_SPACE,
                       guard.REASON_STORE, guard.REASON_HEADER):
            self.assertNotEqual(reason[:1].upper(), 'R')
            reason.encode('ascii')


class TestPartCleanup(_DirBase):
    """ R17 SOLL-3: '.part' files of aborted transfers do not pile up """

    def make_part(self, name, age_days=0):
        path = os.path.join(self.dl, name + guard.PART_EXT)
        with open(path, 'wb') as fh:
            fh.write(b'x')
        t = time.time() - age_days * 86400
        os.utime(path, (t, t))
        return path

    def test_by_age_and_count(self):
        cfg = dict(self.cfg, rx_part_keep_days=14, rx_part_max=3)
        self.make_part('old', 20)
        for i in range(5):
            self.make_part(f'n{i}', 5 - i)          # n0 oldest
        with open(os.path.join(self.dl, 'done.bin'), 'wb') as fh:
            fh.write(b'keep')
        self.assertEqual(cleanup_parts(self.dl, cfg), 3)
        self.assertEqual(sorted(os.listdir(self.dl)), ['done.bin', 'n2.popt-part', 'n3.popt-part', 'n4.popt-part'])

    def test_foreign_part_files_stay(self):
        # R17b F-S1: rx_dir may be shared (e.g. with a browser or another program)
        cfg = dict(self.cfg, rx_part_keep_days=1, rx_part_max=1)
        foreign = []
        for i in range(3):
            path = os.path.join(self.dl, f'download{i}.part')
            with open(path, 'wb') as fh:
                fh.write(b'x')
            os.utime(path, (1, 1))
            foreign.append(path)
        self.make_part('own', 30)
        self.assertEqual(cleanup_parts(self.dl, cfg), 1)
        self.assertTrue(all(os.path.exists(p) for p in foreign))

    def test_zero_keeps_all(self):
        cfg = dict(self.cfg, rx_part_keep_days=0, rx_part_max=0)
        self.make_part('old', 400)
        self.assertEqual(cleanup_parts(self.dl, cfg), 0)

    def test_links_and_active_parts_stay(self):
        cfg = dict(self.cfg, rx_part_keep_days=1, rx_part_max=1)
        outside = os.path.join(self.base, 'outside')
        with open(outside, 'wb') as fh:
            fh.write(b'x')
        os.symlink(outside, os.path.join(self.dl, 'link.popt-part'))
        active = RxFile(cfg, 'busy', 10)
        self.assertEqual(active.open(), '')
        os.utime(active.part_path, (1, 1))          # stalled, very old
        self.make_part('old', 5)
        self.assertEqual(cleanup_parts(self.dl, cfg), 1)
        self.assertTrue(os.path.exists(active.part_path))
        self.assertTrue(os.path.lexists(os.path.join(self.dl, 'link.popt-part')))
        self.assertTrue(os.path.exists(outside))
        active.close()

    def test_runs_on_open(self):
        cfg = dict(self.cfg, rx_part_keep_days=14)
        old = self.make_part('old', 30)
        f = RxFile(cfg, 'new.bin', 1)
        self.assertEqual(f.open(), '')
        f.close()
        self.assertFalse(os.path.exists(old))


class TestPeerCalls(unittest.TestCase):
    """ R17 MUSS-1: the policy uses the L2 call, not the '*** connected to' text """

    def conn(self, l2, text, incoming):
        return mock.Mock(to_call_str_add=l2, to_call_str=text, is_incoming_conn=incoming)

    def test_incoming_uses_l2(self):
        self.assertEqual(peer_calls(self.conn('MD9EVL', 'MD1FRD', True)), ('MD9EVL', ('MD9EVL', 'MD1FRD')))

    def test_outgoing_direct(self):
        self.assertEqual(peer_calls(self.conn('MD1FRD-2', 'MD1FRD-2', False))[0], 'MD1FRD-2')

    def test_outgoing_via_node_is_unknown(self):
        self.assertEqual(peer_calls(self.conn('MD9NOD', 'MD1FRD', False)), ('', ('MD9NOD', 'MD1FRD')))

    def test_no_connection(self):
        self.assertEqual(peer_calls(None), ('', ()))

    def test_deny_checks_all_calls(self):
        cfg = normalize_ft_cfg(dict(getNew_ft_cfg(), rx_policy='always', rx_deny_calls=['MD1FRD']))
        trusted, calls = peer_calls(self.conn('MD9NOD', 'MD1FRD', False))
        self.assertEqual(decide_rx(cfg, trusted, 10, calls), (False, guard.REASON_DENIED))
        trusted, calls = peer_calls(self.conn('MD9NOD', 'MD2XYZ', False))
        self.assertTrue(decide_rx(cfg, trusted, 10, calls)[0])


class TestDecideRx(unittest.TestCase):
    def cfg(self, **kw):
        return normalize_ft_cfg(dict(getNew_ft_cfg(), **kw))

    def test_default_is_safe(self):
        """ default 'ask' without accept dialog -> 'known' with empty list -> refused """
        self.assertEqual(decide_rx(self.cfg(), 'MD1ABC', 10), (False, guard.REASON_DENIED))
        self.assertEqual(getNew_ft_cfg()['rx_policy'], 'ask')
        self.assertEqual(getNew_ft_cfg()['rx_max_size_kb'], 1024)

    def test_known(self):
        cfg = self.cfg(rx_allow_calls=['md1abc'])
        self.assertTrue(decide_rx(cfg, 'MD1ABC-7', 10)[0])       # SSID ignored
        self.assertFalse(decide_rx(cfg, 'MD2XYZ', 10)[0])
        self.assertFalse(decide_rx(cfg, '', 10)[0])

    def test_policies(self):
        self.assertTrue(decide_rx(self.cfg(rx_policy='always'), 'MD1ABC', 10)[0])
        self.assertFalse(decide_rx(self.cfg(rx_policy='never', rx_allow_calls=['MD1ABC']), 'MD1ABC', 10)[0])
        self.assertTrue(decide_rx(self.cfg(rx_policy='ask', rx_policy_headless='always'), 'MD1ABC', 10)[0])
        self.assertFalse(decide_rx(self.cfg(rx_policy='ask', rx_policy_headless='never'), 'MD1ABC', 10)[0])

    def test_deny_wins(self):
        cfg = self.cfg(rx_policy='always', rx_deny_calls=['MD1ABC'], rx_allow_calls=['MD1ABC'])
        self.assertFalse(decide_rx(cfg, 'MD1ABC-1', 10)[0])

    def test_rx_disabled(self):
        self.assertFalse(decide_rx(self.cfg(rx_policy='always', rx_enabled=False), 'MD1ABC', 1)[0])

    def test_call_without_digit_can_be_denied(self):
        # R17 NIT-3: NOCALL / tactical calls
        cfg = self.cfg(rx_policy='always', rx_deny_calls=['nocall'])
        self.assertEqual(cfg['rx_deny_calls'], ['NOCALL'])
        self.assertFalse(decide_rx(cfg, 'NOCALL-1', 10)[0])

    def test_size(self):
        cfg = self.cfg(rx_policy='always', rx_max_size_kb=2)
        self.assertTrue(decide_rx(cfg, 'MD1ABC', 2048)[0])
        self.assertEqual(decide_rx(cfg, 'MD1ABC', 2049), (False, guard.REASON_SIZE))
        self.assertTrue(decide_rx(cfg, 'MD1ABC', None)[0])        # not announced yet
        self.assertTrue(decide_rx(self.cfg(rx_policy='always', rx_max_size_kb=0), 'MD1ABC', 10 ** 12)[0])


class TestFtCfg(TmpDataDirMixin, unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_ft_cfg(None), getNew_ft_cfg())
        got = normalize_ft_cfg({'rx_policy': 'yes', 'rx_policy_headless': 'ask', 'rx_max_size_kb': -1,
                                'rx_min_free_mb': 'x', 'rx_enabled': 1, 'rx_dir': 'a\x00b',
                                'rx_allow_calls': ['md1abc-3', 'MD1ABC', 'not a call', 5],
                                'future': 1})
        self.assertEqual(got['rx_policy'], 'ask')
        self.assertEqual(got['rx_policy_headless'], 'known')
        self.assertEqual(got['rx_max_size_kb'], 1024)
        self.assertEqual(got['rx_min_free_mb'], 50)
        self.assertIs(got['rx_enabled'], True)
        self.assertEqual(got['rx_dir'], '')
        self.assertEqual(got['rx_allow_calls'], ['MD1ABC'])
        self.assertEqual(got['future'], 1)
        dflt = getNew_ft_cfg()
        self.assertEqual((dflt['rx_batch_max_files'], dflt['rx_batch_max_kb'],
                          dflt['rx_part_keep_days'], dflt['rx_part_max']), (20, 4096, 14, 50))
        got = normalize_ft_cfg({'rx_batch_max_files': 0, 'rx_part_max': -5, 'rx_part_keep_days': 'x'})
        self.assertEqual((got['rx_batch_max_files'], got['rx_part_max'], got['rx_part_keep_days']),
                         (20, 50, 14))

    def test_main_cfg_default_save_load(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_ft_cfg(), getNew_ft_cfg())
        cfg.set_ft_cfg({'rx_policy': 'always', 'rx_max_size_kb': 99})
        cfg.save_MAIN_CFG_to_file()
        got = Main_CFG().get_ft_cfg()
        self.assertEqual((got['rx_policy'], got['rx_max_size_kb'], got['rx_policy_headless']),
                         ('always', 99, 'known'))

    def test_export_and_import_normalized(self):
        from cfg import cfg_transfer
        self.assertIn('ft_cfg', cfg_transfer.SECTIONS['general'])
        cfg = Main_CFG()
        doc = cfg_transfer.loads_export(cfg_transfer.dumps_export(cfg_transfer.build_export(cfg)))
        doc['sections']['general']['ft_cfg'] = {'rx_policy': 'bogus', 'rx_max_size_kb': 7,
                                                'rx_allow_calls': ['md3abc-2']}
        cfg_transfer.apply_import(cfg, doc, sections=['general'], backup=False)
        got = cfg.get_ft_cfg()
        self.assertEqual((got['rx_policy'], got['rx_max_size_kb'], got['rx_allow_calls']),
                         ('ask', 7, ['MD3ABC']))

    def test_rx_dir_not_exported_not_imported(self):
        # R17 SOLL-5: a shared config must not redirect received files (e.g. to ~/.ssh)
        from cfg import cfg_transfer
        cfg = Main_CFG()
        own = os.path.join(tempfile.gettempdir(), 'popt_ft_rx_test')   # R83: a folder inside the program folder is
        cfg.set_ft_cfg(dict(cfg.get_ft_cfg(), rx_dir=own))              # refused (cfg/dir_rule.py), outside is fine
        exp = cfg_transfer.loads_export(cfg_transfer.dumps_export(cfg_transfer.build_export(cfg)))
        self.assertNotIn('rx_dir', exp['sections']['general']['ft_cfg'])
        exp['sections']['general']['ft_cfg']['rx_dir'] = os.path.join('~', '.ssh')
        exp['sections']['general']['ft_cfg']['rx_policy'] = 'always'
        cfg_transfer.apply_import(cfg, exp, sections=['general'], backup=False)
        got = cfg.get_ft_cfg()
        self.assertEqual((got['rx_dir'], got['rx_policy']), (own, 'always'))


class _LoopBase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_sec_')
        self.dl = os.path.join(self.base, 'a', 'dl')
        os.makedirs(self.dl)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def written(self):
        return tree_files(self.base)


class TestRxProtocols(_LoopBase):
    """ the guard inside YAPP / AutoBIN reception (foreign sender against PoPT) """

    def test_yapp_traversal_names(self):
        for i, name in enumerate((b'../evil.txt', b'..\\evil.txt', b'C:\\evil.txt', b'/tmp/evil.txt',
                                  b'..', b'', b'\xef\xbc\x8e\xef\xbc\x8e\xef\xbc\x8fevil.txt')):
            with ft_env(self.dl):
                ans = yapp_raw_send(FtLoopback(), name, DATA)
            self.assertIn(b'\x06\x02', ans, name)                    # RF: received
            files = self.written()
            self.assertEqual(len(files), i + 1, (name, files))
            self.assertTrue(all(f.startswith(os.path.join('a', 'dl') + os.sep) for f in files), files)
            self.assertFalse(any(f.endswith(guard.PART_EXT) for f in files), files)

    def test_autobin_traversal_names(self):
        for name in (b'../EVIL.TXT', b'..\\..\\EVIL.TXT', b'C:\\EVIL.TXT', b'..'):
            with ft_env(self.dl):
                ans = autobin_raw_send(FtLoopback(), name, DATA, crc=get_crc(DATA))
            self.assertIn(b'#OK#', ans)
        files = self.written()
        self.assertEqual(len(files), 4, files)
        self.assertTrue(all(f.startswith(os.path.join('a', 'dl') + os.sep) for f in files), files)

    def test_yapp_refused_by_policy(self):
        with ft_env(self.dl, rx_policy='ask', rx_policy_headless='known'):
            lb = FtLoopback()
            ans = yapp_raw_send(lb, b'x.txt', DATA)
        self.assertTrue(ans.startswith(b'\x15'), ans)                # NR on SI
        self.assertIn(b'Not accepted', ans)
        self.assertNotIn(b'\x06\x01', ans)
        self.assertEqual(self.written(), [])
        self.assertIsNone(lb.rx.ft_obj)                             # connection free again

    def test_yapp_known_call_accepted(self):
        with ft_env(self.dl, rx_policy='known', rx_allow_calls=['MD1TX']):
            yapp_raw_send(FtLoopback(), b'x.txt', DATA)
        self.assertEqual(self.written(), [os.path.join('a', 'dl', 'x.txt')])

    def test_yapp_size_over_limit_refused(self):
        with ft_env(self.dl, rx_max_size_kb=1):
            lb = FtLoopback()
            ans = yapp_raw_send(lb, b'big.bin', DATA, size=2000)
        self.assertIn(b'\x06\x01', ans)                             # RR on SI
        self.assertIn(b'\x15\x0eFile too large', ans)                # NR on HD
        self.assertNotIn(b'\x06\x02', ans)
        self.assertEqual(self.written(), [])
        self.assertIsNone(lb.rx.ft_obj)

    def test_yapp_more_data_than_announced_cancelled(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = yapp_raw_send(lb, b'x.bin', DATA, size=100)
        self.assertIn(b'\x18', ans)                                 # CN
        self.assertEqual(self.written(), [os.path.join('a', 'dl', 'x.bin.popt-part')])
        with open(os.path.join(self.dl, 'x.bin.popt-part'), 'rb') as fh:
            self.assertLessEqual(len(fh.read()), 100)
        self.assertIsNone(lb.rx.ft_obj)

    def test_yapp_bad_size_refused(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'\x05\x01')
            lb.rx._ft_cron()
            lb.inject_rx(b'\x01\x05x.txt')                          # no NUL, no size
            ans = b''
            for _ in range(6):
                lb.rx._ft_cron()
                ans += bytes(lb.rx.tx_wire)
                lb.rx.tx_wire = bytearray()
        self.assertIn(b'\x15\x0aBad header', ans)
        self.assertEqual(self.written(), [])
        self.assertIsNone(lb.rx.ft_obj)

    def test_spoofed_connected_to_text_ignored(self):
        # R17 MUSS-1: MD9EVL connects to us and sends '*** connected to MD1FRD' (ax25Connection
        # then sets to_call_str = 'MD1FRD'). The allow list must not see MD1FRD.
        with ft_env(self.dl, rx_policy='known', rx_allow_calls=['MD1FRD']):
            lb = FtLoopback()
            lb.rx.to_call_str_add = 'MD9EVL'
            lb.rx.to_call_str = 'MD1FRD'
            ans = yapp_raw_send(lb, b'x.txt', DATA)
            self.assertIn(b'Not accepted', ans)
            lb = FtLoopback()
            lb.rx.to_call_str_add = 'MD9EVL'
            lb.rx.to_call_str = 'MD1FRD'
            ans = autobin_raw_send(lb, b'X.TXT', DATA)
            self.assertEqual(ans, b'#NO#Not accepted\r')
        self.assertEqual(self.written(), [])

    def test_spoofed_text_does_not_bypass_deny(self):
        with ft_env(self.dl, rx_policy='always', rx_deny_calls=['MD1TX']):
            lb = FtLoopback()
            lb.rx.to_call_str = 'MD1XYZ'
            ans = yapp_raw_send(lb, b'x.txt', DATA)
        self.assertIn(b'Not accepted', ans)
        self.assertEqual(self.written(), [])

    def test_refusal_log_says_how_to_allow(self):
        # R17 SOLL-4 / N48: a clear log line with the way to allow (once a minute per peer: R40 SOLL-2)
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()
        with ft_env(self.dl, rx_policy='ask', rx_policy_headless='known'), \
                self.assertLogs('PoPT', level='WARNING') as log:
            autobin_raw_send(FtLoopback(), b'X.TXT', DATA)
        text = '\n'.join(log.output)
        self.assertIn("'X.TXT'", text)
        self.assertIn('MD1TX', text)
        self.assertIn('ft_cfg.rx_policy', text)
        self.assertIn('rx_allow_calls', text)

    def test_yapp_size_zero(self):
        # R17 SOLL-1: HD with size 0 followed by data must not give an unlimited write
        with ft_env(self.dl, rx_max_size_kb=0):
            lb = FtLoopback()
            ans = yapp_raw_send(lb, b'zero.bin', b'x' * 3000, size=0)
        self.assertIn(b'\x18', ans)                                 # CN
        self.assertEqual(self.written(), [os.path.join('a', 'dl', 'zero.bin.popt-part')])
        self.assertEqual(os.path.getsize(os.path.join(self.dl, 'zero.bin.popt-part')), 0)
        with ft_env(self.dl):
            yapp_raw_send(FtLoopback(), b'empty.bin', b'', size=0)
        self.assertEqual(os.path.getsize(os.path.join(self.dl, 'empty.bin')), 0)

    def test_yapp_batch(self):
        # R17 SOLL-2: several files after one SI: each counted from 0, RAM does not grow
        files = [(b'f%d.bin' % i, bytes([i]) * 1000, None) for i in range(5)]
        with ft_env(self.dl):
            lb = FtLoopback()
            ans = yapp_raw_send_batch(lb, files)
        self.assertEqual(ans.count(b'\x06\x02'), 5, ans)              # RF per file
        for name, data, _ in files:
            with open(os.path.join(self.dl, name.decode()), 'rb') as fh:
                self.assertEqual(fh.read(), data)
        self.assertIsNone(lb.rx.ft_obj)

    def test_yapp_batch_limits(self):
        files = [(b'f%d.bin' % i, b'x' * 1000, None) for i in range(5)]
        with ft_env(self.dl, rx_batch_max_files=2):
            lb = FtLoopback()
            ft_objs = []
            orig = lb.rx._ft_check_incoming_ft

            def keep(data):
                orig(data)
                if lb.rx.ft_obj is not None and lb.rx.ft_obj not in ft_objs:
                    ft_objs.append(lb.rx.ft_obj)
            lb.rx._ft_check_incoming_ft = keep
            ans = yapp_raw_send_batch(lb, files)
        self.assertIn(b'Too many files', ans)
        self.assertEqual(sorted(self.written()), [os.path.join('a', 'dl', 'f0.bin'),
                                                  os.path.join('a', 'dl', 'f1.bin')])
        self.assertEqual(ft_objs[0].raw_data, b'')                     # nothing kept in RAM
        shutil.rmtree(self.dl)
        os.makedirs(self.dl)
        with ft_env(self.dl, rx_batch_max_kb=2):
            ans = yapp_raw_send_batch(FtLoopback(), files)
        self.assertIn(b'Too many files', ans)
        self.assertEqual(len(self.written()), 2)

    def test_bin_without_name_refused_by_policy(self):
        # R17 SOLL-6: '#BIN#<size>' (no name) takes the same way through the policy
        with ft_env(self.dl, rx_policy='never'):
            lb = FtLoopback()
            lb.inject_rx(b'#BIN#%d\r' % len(DATA))
            ans = b''
            for _ in range(6):
                lb.rx._ft_cron()
                ans += bytes(lb.rx.tx_wire)
                lb.rx.tx_wire = bytearray()
        self.assertEqual(ans, b'#NO#Not accepted\r')
        self.assertEqual(self.written(), [])
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'#BIN#%d\r' % len(DATA))
            ans = b''
            for _ in range(4):
                lb.rx._ft_cron()
                ans += bytes(lb.rx.tx_wire)
                lb.rx.tx_wire = bytearray()
            self.assertIn(b'#OK#', ans)
            lb.inject_rx(DATA)
            for _ in range(6):
                lb.rx._ft_cron()
        files = self.written()
        self.assertEqual(len(files), 1, files)
        self.assertRegex(files[0], r'ft_\d{8}_\d{6}')               # fallback name

    def test_autobin_refused_by_policy(self):
        with ft_env(self.dl, rx_policy='never'):
            lb = FtLoopback()
            ans = autobin_raw_send(lb, b'X.TXT', DATA)
        self.assertEqual(ans, b'#NO#Not accepted\r')
        self.assertEqual(self.written(), [])
        self.assertIsNone(lb.rx.ft_obj)

    def test_autobin_size_over_limit_refused(self):
        with ft_env(self.dl, rx_max_size_kb=1):
            ans = autobin_raw_send(FtLoopback(), b'X.TXT', DATA, size=5000)
        self.assertEqual(ans, b'#NO#File too large\r')
        self.assertEqual(self.written(), [])

    def test_rx_disabled_stays_qso_text(self):
        with ft_env(self.dl, rx_enabled=False):
            lb = FtLoopback()
            autobin_raw_send(lb, b'X.TXT', DATA)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertTrue(lb.rx.qso_rx.startswith(b'#BIN#'))
        self.assertEqual(self.written(), [])

    def test_abort_keeps_part(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'#BIN#%d#|0#$0#A.BIN\r' % len(DATA))
            for _ in range(3):
                lb.rx._ft_cron()
            lb.inject_rx(DATA[:100])
            lb.rx._ft_cron()
            lb.rx.ft_obj.ft_abort()                                 # e.g. disconnect
        self.assertEqual(self.written(), [os.path.join('a', 'dl', 'A.BIN.popt-part')])
        self.assertIsNone(lb.rx.ft_obj.class_protocol.file)        # closed, no handle left

    def test_popt_to_popt_still_works(self):
        src = os.path.join(self.base, 'src.bin')
        with open(src, 'wb') as fh:
            fh.write(DATA)
        for proto, name in (('AutoBin', 'SRC.BIN'), ('Yapp', 'src.bin'), ('YappC', 'src.bin')):
            with ft_env(self.dl):
                lb = FtLoopback(pac_len=64)
                lb.start_tx(src, proto)
                self.assertTrue(lb.run(), proto)
            with open(os.path.join(self.dl, name), 'rb') as fh:
                self.assertEqual(fh.read(), DATA, proto)
            os.remove(os.path.join(self.dl, name))
        self.assertEqual(self.written(), ['src.bin'])

    def test_popt_to_popt_refused_ends_both_sides(self):
        """ the sender understands NR / #NO# and stops (no hanging transfer, no CN/#ABORT#) """
        src = os.path.join(self.base, 'src.bin')
        with open(src, 'wb') as fh:
            fh.write(DATA)
        for proto in ('AutoBin', 'Yapp', 'YappC'):
            with ft_env(self.dl, rx_policy='never'):
                lb = FtLoopback(pac_len=64)
                lb.start_tx(src, proto)
                self.assertTrue(lb.run(), proto)
            sent_by_tx = b''.join(f for c, f in lb.wire_log if c == 'MD1TX')
            self.assertNotIn(b'#ABORT#', sent_by_tx, proto)
            self.assertNotIn(b'\x18', sent_by_tx, proto)
            self.assertNotIn(DATA[:64], sent_by_tx, proto)
        self.assertEqual(self.written(), ['src.bin'])


if __name__ == '__main__':
    unittest.main()
