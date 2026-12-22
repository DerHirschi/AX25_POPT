"""
Uploads to the file area (DEV-FileTransfer S5b): ax25/ax25_ft/share_upload.py and FS PUT/UPL/RELEASE/UDEL.
Temp folders only; the quarantine root is patched (share_upload.UPLOAD_ROOT).
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft import share_upload as su
from ax25.ax25_ft.share_area import ShareArea
from cli.cli_commands import cli_cmd_share as cs
from cfg.ft_cfg import normalize_ft_cfg
from ft_loopback import ft_env
from test_ft_didadit import PrepLoopback as FtLoopback   # waits for the DIDADIT MD5/gzip worker
from test_ft_share import FakeCli, write

DATA = bytes(range(256)) * 20      # 5120 bytes


class Auth:
    def __init__(self, ok):
        self.is_auth = ok


class Rights:
    def __init__(self, file_sysop):
        self.file_sysop = file_sysop

    def is_cli_right(self, call, right, is_auth):
        return self.file_sysop and right == cs.RIGHT_FILE_SYSOP and is_auth


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_upl_')
        self.qroot = os.path.join(self.base, 'ft_share_upload')
        self.share = os.path.join(self.base, 'ft_share')
        os.makedirs(self.share)
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src', 'up.bin')
        write(self.src, DATA)
        p = mock.patch.object(su, 'UPLOAD_ROOT', self.qroot)
        p.start()
        self.addCleanup(p.stop)
        su._grants.clear()
        su._reserved.clear()
        self.addCleanup(su._reserved.clear)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    @staticmethod
    def cfg(**kw):
        raw = dict(share_enabled=True, share_upload_enabled=True)
        raw.update(kw)
        return normalize_ft_cfg(raw)


class TestGrant(_Base):
    def test_cfg_defaults_and_limits(self):
        d = normalize_ft_cfg({})
        self.assertFalse(d['share_upload_enabled'])
        self.assertEqual((d['share_upload_max_file_kb'], d['share_upload_call_kb'], d['share_upload_total_kb']),
                         (1024, 4096, 32768))
        self.assertEqual(normalize_ft_cfg({'share_upload_call_kb': 0})['share_upload_call_kb'], 4096)
        self.assertEqual(normalize_ft_cfg({'share_upload_enabled': 'yes'})['share_upload_enabled'], False)

    def test_disabled_and_bad_call(self):
        conn = object.__new__(type('C', (), {}))
        self.assertIsNone(su.grant_upload(conn, 'MD1ABC', self.cfg(share_upload_enabled=False))[0])
        self.assertIsNone(su.grant_upload(conn, '../x', self.cfg())[0])
        self.assertFalse(os.path.exists(self.qroot))

    def test_quarantine_created_private(self):
        conn = type('C', (), {})()
        grant, reason = su.grant_upload(conn, 'md1abc-7', self.cfg())
        self.assertEqual(reason, '')
        self.assertEqual(grant.call, 'MD1ABC')
        self.assertTrue(os.path.isdir(self.qroot))
        if os.name == 'posix':
            self.assertEqual(os.stat(self.qroot).st_mode & 0o777, 0o700)

    def test_limits(self):
        conn = type('C', (), {})()
        grant, _ = su.grant_upload(conn, 'MD1ABC', self.cfg(share_upload_max_file_kb=10))
        self.assertEqual(grant.max_bytes, 10 * 1024)
        write(os.path.join(self.qroot, 'MD1ABC', 'old.bin'), b'x' * 3 * 1024)
        grant, _ = su.grant_upload(conn, 'MD1ABC', self.cfg(share_upload_call_kb=4))
        self.assertEqual(grant.max_bytes, 1024)               # per call: 4 KB - 3 KB on disk
        grant, reason = su.grant_upload(conn, 'MD1ABC', self.cfg(share_upload_call_kb=3))
        self.assertIsNone(grant)
        self.assertIn('full', reason)
        write(os.path.join(self.qroot, 'MD2XYZ', 'big.bin'), b'x' * 6 * 1024)
        grant, reason = su.grant_upload(conn, 'MD3NEW', self.cfg(share_upload_total_kb=9))
        self.assertIsNone(grant)                              # total: 9 KB on disk already

    def test_reservation_counts_for_others(self):
        a, b = type('C', (), {})(), type('C', (), {})()
        g1, _ = su.grant_upload(a, 'MD1ABC', self.cfg(share_upload_max_file_kb=6, share_upload_total_kb=10))
        self.assertEqual(g1.max_bytes, 6 * 1024)
        g2, _ = su.grant_upload(b, 'MD2XYZ', self.cfg(share_upload_max_file_kb=6, share_upload_total_kb=10))
        self.assertEqual(g2.max_bytes, 4 * 1024)              # 6 KB granted to MD1ABC, not yet received
        su.cancel_grant(a)
        g3, _ = su.grant_upload(b, 'MD2XYZ', self.cfg(share_upload_max_file_kb=6, share_upload_total_kb=10))
        self.assertEqual(g3.max_bytes, 6 * 1024)              # the new grant of b replaces its old one

    def test_grant_expires_and_is_taken_once(self):
        conn = type('C', (), {})()
        grant, _ = su.grant_upload(conn, 'MD1ABC', self.cfg())
        ft = type('F', (), {'connection': conn})()
        self.assertIs(su.take_grant(ft), grant)
        self.assertIs(su.take_grant(ft), grant)                 # kept on the transfer
        self.assertIsNone(su.take_grant(type('F', (), {'connection': conn})()))
        su.done_grant(grant)                                    # FileTransport.ft_end
        self.assertEqual(su._reserved, {})
        grant, _ = su.grant_upload(conn, 'MD1ABC', self.cfg())
        grant.created -= su.GRANT_WAIT_S + 1
        self.assertIsNone(su.take_grant(type('F', (), {'connection': conn})()))
        self.assertEqual(su._reserved, {})

    @unittest.skipUnless(hasattr(os, 'symlink'), 'no symlinks')
    def test_quarantine_link_refused(self):
        other = os.path.join(self.base, 'elsewhere')
        os.makedirs(other)
        try:
            os.symlink(other, self.qroot)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks not allowed')
        self.assertIsNone(su.grant_upload(type('C', (), {})(), 'MD1ABC', self.cfg())[0])
        os.unlink(self.qroot)
        os.makedirs(self.qroot)
        os.symlink(other, os.path.join(self.qroot, 'MD1ABC'))
        self.assertEqual(su.call_dir('MD1ABC', True), '')


class TestUploadTransfer(_Base):
    """ MD1TX (tx side of the loopback) uploads to MD2RX (PoPT, the file area) """

    def run_upload(self, proto, rx_policy='never', name='', data=DATA, ok=True, **cfg):
        with ft_env(self.dl, rx_policy=rx_policy, share_enabled=True, share_upload_enabled=True, **cfg):
            lb = FtLoopback(pac_len=128)
            grant, reason = su.grant_upload(lb.rx, lb.rx.to_call_str, normalize_ft_cfg(
                dict(share_upload_enabled=True, **cfg)), name)
            self.assertEqual(reason, '')
            write(self.src, data)
            lb.start_tx(self.src, proto)
            done = lb.run()
            if ok:
                self.assertTrue(done, proto)
        return lb, grant

    def stored(self, name):
        path = os.path.join(self.qroot, 'MD1TX', name)
        with open(path, 'rb') as fh:
            return fh.read()

    def test_all_protocols_into_quarantine(self):
        for proto, name in (('AutoBin', 'UP.BIN'), ('Yapp', 'up.bin'), ('DIDADIT', 'up.bin')):
            lb, grant = self.run_upload(proto)
            self.assertEqual(self.stored(name), DATA, proto)
            self.assertEqual(os.listdir(self.dl), [], proto)            # never in rx_dir
            self.assertEqual(os.listdir(self.share), [], proto)         # never in the area
            self.assertTrue(grant.used)
            self.assertEqual(su._reserved, {}, proto)
            shutil.rmtree(os.path.join(self.qroot, 'MD1TX'))

    def test_name_from_command(self):
        self.run_upload('Yapp', name='../../Wunsch name.txt')
        self.assertEqual(self.stored('Wunsch name.txt'), DATA)

    def test_too_large_refused(self):
        with self.assertLogs('PoPT', level='WARNING') as log:
            self.run_upload('Yapp', data=b'x' * 3000, ok=False, share_upload_max_file_kb=2)
        text = '\n'.join(log.output)
        self.assertIn('File too large', text)                           # refused as too large ...
        self.assertNotIn('internal error', text)                        # ... not by a NameError
        self.assertFalse(os.path.exists(os.path.join(self.qroot, 'MD1TX', 'up.bin')))

    def test_without_grant_normal_policy(self):
        with ft_env(self.dl, rx_policy='never'):
            lb = FtLoopback(pac_len=128)
            lb.start_tx(self.src, 'Yapp')
            with self.assertLogs('PoPT', level='WARNING'):
                lb.run()
        self.assertFalse(os.path.exists(self.qroot))

    def test_grant_only_for_the_own_connection(self):
        with ft_env(self.dl, rx_policy='never'):
            lb = FtLoopback(pac_len=128)
            other = FtLoopback(pac_len=128)
            su.grant_upload(other.rx, 'MD1TX', self.cfg())
            lb.start_tx(self.src, 'Yapp')
            with self.assertLogs('PoPT', level='WARNING'):
                lb.run()
        self.assertFalse(os.path.exists(os.path.join(self.qroot, 'MD1TX', 'up.bin')))

    def test_grant_of_another_call_refused(self):
        with ft_env(self.dl, rx_policy='never'):
            lb = FtLoopback(pac_len=128)
            su.grant_upload(lb.rx, 'MD5OTH', self.cfg())        # e.g. text call differs from the L2 call
            lb.start_tx(self.src, 'Yapp')
            with self.assertLogs('PoPT', level='WARNING'):
                lb.run()
        self.assertEqual(su.list_uploads(), [])

    def test_deny_list_wins(self):
        with ft_env(self.dl, rx_policy='never', rx_deny_calls=['MD1TX']):
            lb = FtLoopback(pac_len=128)
            su.grant_upload(lb.rx, 'MD1TX', self.cfg())
            lb.start_tx(self.src, 'Yapp')
            with self.assertLogs('PoPT', level='WARNING'):
                lb.run()
        self.assertFalse(os.path.exists(os.path.join(self.qroot, 'MD1TX', 'up.bin')))


class TestSysop(_Base):
    def setUp(self):
        super().setUp()
        write(os.path.join(self.qroot, 'MD1ABC', 'news.txt'), b'news')
        write(os.path.join(self.qroot, 'MD1ABC', 'x.popt-part'), b'part')
        write(os.path.join(self.qroot, 'MD2XYZ', 'pic.png'), b'png')
        os.makedirs(os.path.join(self.share, 'docs'))
        self.area = ShareArea(self.share)

    def test_list(self):
        self.assertEqual([(c, e.name) for c, e in su.list_uploads()],
                         [('MD1ABC', 'news.txt'), ('MD2XYZ', 'pic.png')])
        self.assertEqual([(c, e.name) for c, e in su.list_uploads('md1abc-3')], [('MD1ABC', 'news.txt')])

    def test_release_and_no_overwrite(self):
        write(os.path.join(self.share, 'docs', 'news.txt'), b'old')
        ok, name = su.release('MD1ABC', 'NEWS.TXT', self.area, ('docs',))
        self.assertTrue(ok)
        self.assertEqual(name, 'news_1.txt')
        with open(os.path.join(self.share, 'docs', 'news.txt'), 'rb') as fh:
            self.assertEqual(fh.read(), b'old')
        self.assertEqual(os.stat(os.path.join(self.share, 'docs', 'news_1.txt')).st_nlink, 1)
        self.assertFalse(os.path.exists(os.path.join(self.qroot, 'MD1ABC', 'news.txt')))
        self.assertEqual(self.area.find_file(('docs',), 'news_1.txt').size, 4)

    def test_release_bad_names(self):
        for call, name, rel in (('MD1ABC', '../news.txt', ()), ('..', 'news.txt', ()),
                                ('MD1ABC', 'x.popt-part', ()), ('MD1ABC', 'news.txt', ('nope',)),
                                ('MD1ABC', 'news.txt', ('..',))):
            self.assertFalse(su.release(call, name, self.area, rel)[0], (call, name, rel))

    def test_discard(self):
        self.assertFalse(su.discard('MD2XYZ', 'news.txt')[0])
        self.assertTrue(su.discard('MD1ABC', 'news.txt')[0])
        self.assertFalse(os.path.exists(os.path.join(self.qroot, 'MD1ABC', 'news.txt')))


class TestCliUpload(_Base):
    def make(self, auth=True, file_sysop=False, **cfg):
        raw = dict(share_enabled=True, share_upload_enabled=True)
        raw.update(cfg)
        env = ft_env(self.dl, **raw)
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        self.lb = FtLoopback(pac_len=128)
        self.cli = FakeCli(self.lb.rx)
        self.cli._BaycomAuth_srv = Auth(auth)
        self.cli.rights_manager = Rights(file_sysop)
        self.mod = cs.CliCmdShare(self.cli, area=ShareArea(self.share))
        return self.mod

    def fs(self, *args):
        self.cli.parameter = [a.encode() for a in args]
        return self.mod.cmd_fs()

    def test_put_needs_login(self):
        self.make(auth=False)
        self.assertIn('login', self.fs('PUT'))
        self.assertIsNone(su.pending_grant(self.lb.rx))

    def test_put_disabled(self):
        self.make(share_upload_enabled=False)
        self.assertIn('not enabled', self.fs('YPUT'))

    def test_put_and_upload(self):
        self.make()
        out = self.fs('YPUT')
        self.assertIn('YAPP', out)
        self.assertIn('quarantine', out)
        self.assertIsNotNone(su.pending_grant(self.lb.rx))
        self.lb.start_tx(self.src, 'Yapp')
        self.assertTrue(self.lb.run())
        self.assertIn('up.bin', self.fs('UPL'))
        self.assertIn('Only for the file sysop', self.fs('RELEASE', 'MD1TX', 'up.bin'))

    def test_put_while_busy(self):
        self.make()
        self.lb.rx.ft_queue.append(object())
        self.assertIn('running', self.fs('PUT'))

    def test_bad_name(self):
        self.make()
        self.assertIn('Bad file name', self.fs('PUT', '..'))

    def test_sysop_release_and_udel(self):
        write(os.path.join(self.qroot, 'MD1ABC', 'news.txt'), b'news')
        write(os.path.join(self.qroot, 'MD1ABC', 'old.txt'), b'old')
        write(os.path.join(self.qroot, 'MD1TX', 'mine.txt'), b'mine')
        self.make(file_sysop=True)
        self.assertIn('MD1ABC/news.txt', self.fs('UPL'))
        self.assertIn('Released as /news.txt', self.fs('RELEASE', 'MD1ABC', 'news.txt'))
        self.assertTrue(os.path.isfile(os.path.join(self.share, 'news.txt')))
        self.assertIn('Deleted', self.fs('UDEL', 'MD1ABC', 'old.txt'))
        self.assertIn('Deleted', self.fs('UDEL', 'mine.txt'))

    def test_user_sees_and_deletes_only_own(self):
        write(os.path.join(self.qroot, 'MD1ABC', 'news.txt'), b'news')
        write(os.path.join(self.qroot, 'MD1TX', 'mine.txt'), b'mine')
        self.make()
        out = self.fs('UPL')
        self.assertIn('mine.txt', out)
        self.assertNotIn('news.txt', out)
        self.assertNotIn('Deleted', self.fs('UDEL', 'MD1ABC', 'news.txt'))
        self.assertTrue(os.path.isfile(os.path.join(self.qroot, 'MD1ABC', 'news.txt')))

    def test_sysop_right_needs_login(self):
        write(os.path.join(self.qroot, 'MD1ABC', 'news.txt'), b'news')
        self.make(auth=False, file_sysop=True)
        self.assertIn('Only for the file sysop', self.fs('RELEASE', 'MD1ABC', 'news.txt'))

    def test_cleanup_drops_grant(self):
        self.make()
        self.fs('PUT')
        self.mod.cleanup()
        self.assertIsNone(su.pending_grant(self.lb.rx))


if __name__ == '__main__':
    unittest.main()
