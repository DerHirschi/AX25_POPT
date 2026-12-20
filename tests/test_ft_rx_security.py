import cli  # noqa: F401  (import order: avoids circular imports)
"""
Safe file reception (DEV-FileTransfer S1, KOORDINATION>FILETRANSFER-2; PLAN_DATEI.md R-S1/R-S3):
file name sanitizer, realpath check, '.part' + rename without overwriting, size limit,
accept policy. One test per way out of the target directory. Calls are invented (MD<n>xxx).
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import ax25.ax25_ft.ft_rx_guard as guard
from ax25.ax25_ft.ft_rx_guard import sanitize_filename, RxFile, decide_rx, rx_root
from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from fnc.crc_fnc import get_crc
from ft_loopback import FtLoopback, ft_env, tree_files, yapp_raw_send, autobin_raw_send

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
        self.assertEqual(sanitize_filename(b'bad\xff.txt'), 'bad_.txt')

    def test_too_long(self):
        got = sanitize_filename('a' * 300 + '.txt')
        self.assertLessEqual(len(got), guard.MAX_NAME_LEN)
        self.assertTrue(got.endswith('.txt'))

    def test_part_extension_is_not_kept(self):
        self.assertEqual(sanitize_filename('x.part'), 'x_part')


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
        self.assertEqual(os.listdir(self.dl), ['a.bin.part'])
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
        with open(os.path.join(self.dl, 'a.bin.part'), 'wb') as fh:
            fh.write(b'half')
        self.rx('a.bin').finalize()
        self.assertEqual(sorted(os.listdir(self.dl)), ['a.bin.part', 'a_1.bin'])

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
        os.symlink(outside, os.path.join(self.dl, 'p.txt.part'))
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
        self.assertEqual(os.listdir(self.dl), ['a.bin.part'])

    def test_size_limit(self):
        cfg = dict(self.cfg, rx_max_size_kb=1)
        self.assertEqual(RxFile(cfg, 'a', 1025).open(), guard.REASON_SIZE)
        f = RxFile(cfg, 'a', 0)             # size unknown: limit while writing
        self.assertEqual(f.open(), '')
        self.assertTrue(f.write(b'x' * 1024))
        self.assertFalse(f.write(b'x'))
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
            self.assertFalse(any(f.endswith('.part') for f in files), files)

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
        self.assertEqual(self.written(), [os.path.join('a', 'dl', 'x.bin.part')])
        with open(os.path.join(self.dl, 'x.bin.part'), 'rb') as fh:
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
        self.assertEqual(self.written(), [os.path.join('a', 'dl', 'A.BIN.part')])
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
