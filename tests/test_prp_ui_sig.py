"""
PRIO 76 U2: signatures of PRP datagrams over UI (prp/prp_ui/ui_sig.py), review SECURITY>PRP-23:
key only local (MUSS-1), valid tags accepted after bad ones (SOLL-1), counter on disk before use (SOLL-2),
answer bound to the request counter (SOLL-3), fail closed (B-0318).
"""
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from prp.prp_admin.prp_admin_modules.prpAdminMod_files import is_denied
from prp.prp_ui import ui_sig
from prp.prp_ui.ui_sig import UISigStore, format_key, make_tag, pair_id, parse_key

KEY = bytes(range(16))
A, B = 'MD1ABC', 'MD2XYZ-3'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class KeyTextTest(unittest.TestCase):
    def test_round_trip(self):
        text = format_key(KEY)
        self.assertEqual(text.count('-'), 7)
        self.assertEqual(parse_key(text), KEY)
        self.assertEqual(parse_key(text.replace('-', ' ').upper()), KEY)
        for bad in ('', '00', 'zz' * 16, KEY.hex() + '00'):
            with self.assertRaises(ValueError):
                parse_key(bad)

    def test_pair_is_symmetric_and_exact(self):
        self.assertEqual(pair_id(A, B), pair_id(B.lower(), A))
        self.assertNotEqual(pair_id(A, 'MD2XYZ'), pair_id(A, B))
        with self.assertRaises(ValueError):
            pair_id(A, A)

    def test_tag_binds_direction_and_request(self):
        t = make_tag(KEY, A, B, 1, 7, 5, b'x')
        self.assertEqual(len(t), ui_sig.TAG_LEN)
        self.assertNotEqual(t, make_tag(KEY, B, A, 1, 7, 5, b'x'))
        self.assertNotEqual(t, make_tag(KEY, A, B, 1, 7, 5, b'x', req_counter=3))
        self.assertNotEqual(make_tag(KEY, A, B, 1, 7, 5, b'x', req_counter=3),
                            make_tag(KEY, A, B, 1, 7, 5, b'x', req_counter=259))

    def test_key_file_not_remote_readable(self):
        self.assertTrue(is_denied('prp_ui_keys.json'))
        self.assertTrue(is_denied('data/PRP_UI_KEYS.json.tmp'))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, ui_sig.FILE_NAME)
        self.clock = Clock()
        self.sec = mock.MagicMock()

    def _store(self, path=None):
        return UISigStore(path or self.path, clock=self.clock, security=lambda: self.sec)

    def _pair(self):
        """ station A and station B, each with its own file, same key entered at both ends """
        a = self._store()
        b = self._store(os.path.join(self.dir, 'b.json'))
        a.set_key(A, B, KEY)
        b.set_key(B, A, KEY)
        return a, b

    def test_request_and_answer(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 9, b'get')
        self.assertTrue(b.verify(A, B, 1, 9, ctr, b'get', tag))
        actr, atag = b.sign(B, A, 1, 9, b'state', req_counter=ctr)
        self.assertTrue(a.verify(B, A, 1, 9, actr, b'state', atag, req_counter=ctr))

    def test_replay_and_old_answer_refused(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 9, b'set')
        self.assertTrue(b.verify(A, B, 1, 9, ctr, b'set', tag))
        self.assertFalse(b.verify(A, B, 1, 9, ctr, b'set', tag))              # replay
        actr, atag = b.sign(B, A, 1, 9, b'ok', req_counter=ctr)
        ctr2, _tag2 = a.sign(A, B, 1, 9, b'set')                              # next request, same id
        self.assertFalse(a.verify(B, A, 1, 9, actr, b'ok', atag, req_counter=ctr2))   # old answer

    def test_reflected_frame_refused(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 9, b'set')
        self.assertFalse(a.verify(B, A, 1, 9, ctr, b'set', tag))              # our own frame sent back

    def test_unknown_pair_dropped_quietly(self):
        a = self._store()
        self.assertFalse(a.verify('MD5ZZZ', A, 1, 1, 1, b'x', b'123456'))
        self.sec.notice.assert_not_called()
        with self.assertRaises(KeyError):
            a.sign(A, 'MD5ZZZ', 1, 1, b'x')

    def test_counter_on_disk_before_use(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 1, b'x')
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['pairs'][pair_id(A, B)]['ctr'], {f'{A}>{B}': ctr})
        self.assertTrue(b.verify(A, B, 1, 1, ctr, b'x', tag))
        b2 = self._store(os.path.join(self.dir, 'b.json'))                     # after a restart
        self.assertFalse(b2.verify(A, B, 1, 1, ctr, b'x', tag))

    @unittest.skipIf(os.name == 'nt', 'Windows has no POSIX mode bits (chmod sets only read-only); the key file is protected by the ACL of the user profile')
    def test_file_mode_0600(self):
        self._pair()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    @unittest.skipUnless(hasattr(os, 'fchmod'), 'no Unix rights')
    def test_old_tmp_with_loose_rights(self):
        """ O_CREAT keeps the rights of an old .tmp: the key must not land in a 0644 file """
        with open(self.path + '.tmp', 'w') as f:
            f.write('old')
        os.chmod(self.path + '.tmp', 0o644)
        self._pair()
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    @unittest.skipUnless(hasattr(os, 'fchmod'), 'no Unix rights')
    def test_rights_error_stores_no_key(self):
        store = self._store(self.path)
        with mock.patch.object(ui_sig.os, 'fchmod', side_effect=OSError('rights')):
            with self.assertRaises(OSError):
                store.set_key(A, B, bytes(16))
        self.assertFalse(store.has_key(A, B))
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(self.path + '.tmp'))

    @unittest.skipIf(os.name == 'nt', 'POSIX only')
    def test_folder_synced_after_rename(self):
        """ SECURITY>PRP-24 SOLL-B: the rename is made durable (fsync of the folder) """
        store = self._store(self.path)
        with mock.patch.object(ui_sig.os, 'fsync', wraps=os.fsync) as sync:
            store.set_key(A, B, KEY)
        self.assertEqual(sync.call_count, 2)                                 # file, then folder

    @unittest.skipIf(os.name == 'nt', 'POSIX only')
    def test_folder_sync_error_logged_not_raised(self):
        store = self._store(self.path)
        real_open = os.open

        def fake_open(path, flags, *args):
            if os.path.isdir(path):
                raise OSError('folder')
            return real_open(path, flags, *args)
        with mock.patch.object(ui_sig.os, 'open', side_effect=fake_open), \
                mock.patch.object(ui_sig, 'log_throttled') as log:
            store.set_key(A, B, KEY)
        self.assertTrue(store.has_key(A, B))
        self.assertTrue(log.called)

    def test_save_error_sign_raises_and_keeps_counter(self):
        a, b = self._pair()
        with mock.patch.object(ui_sig.os, 'replace', side_effect=OSError('disk')):
            with self.assertRaises(OSError):
                a.sign(A, B, 1, 1, b'x')
        ctr, _tag = a.sign(A, B, 1, 1, b'x')
        self.assertEqual(ctr, 1)

    def test_save_error_verify_refuses(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 1, b'x')
        with mock.patch.object(ui_sig.os, 'replace', side_effect=OSError('disk')):
            self.assertFalse(b.verify(A, B, 1, 1, ctr, b'x', tag))
        self.assertTrue(b.verify(A, B, 1, 1, ctr, b'x', tag))                 # not consumed by the failure

    def test_broken_file_accepts_nothing(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 1, b'x')
        with open(os.path.join(self.dir, 'b.json'), 'w', encoding='utf-8') as f:
            f.write('{kaputt')
        b2 = self._store(os.path.join(self.dir, 'b.json'))
        self.assertFalse(b2.verify(A, B, 1, 1, ctr, b'x', tag))
        self.assertFalse(b2.usable)
        with self.assertRaises(OSError):
            b2.sign(B, A, 1, 1, b'x')
        with self.assertRaises(OSError):
            b2.set_key(B, A, KEY)

    def test_bad_tags_notice_then_quiet_valid_still_accepted(self):
        a, b = self._pair()
        for _ in range(ui_sig.FAIL_LIMIT):
            self.assertFalse(b.verify(A, B, 1, 1, 99, b'x', b'\0' * 6, ip='192.0.2.10'))
        self.assertEqual(self.sec.notice.call_count, ui_sig.FAIL_LIMIT)
        self.sec.notice.assert_called_with('prp', 'prp_ui_bad_tag', severity='warn', ref='call:MD1ABC',
                                           text=mock.ANY)
        self.sec.report.assert_called_with('axip', '192.0.2.10', 'prp_ui_bad_tag')
        self.assertFalse(b.verify(A, B, 1, 1, 99, b'x', b'\0' * 6))
        self.assertEqual(self.sec.notice.call_count, ui_sig.FAIL_LIMIT)        # paused, not logged
        ctr, tag = a.sign(A, B, 1, 1, b'x')
        self.assertTrue(b.verify(A, B, 1, 1, ctr, b'x', tag))                 # the real owner is not locked out
        self.clock.now += ui_sig.FAIL_QUIET_S
        b.verify(A, B, 1, 1, 99, b'x', b'\0' * 6)
        self.assertEqual(self.sec.notice.call_count, ui_sig.FAIL_LIMIT + 1)

    def test_notice_error_still_refuses(self):
        a, b = self._pair()
        self.sec.notice.side_effect = RuntimeError('sec')
        self.assertFalse(b.verify(A, B, 1, 1, 1, b'x', b'\0' * 6))

    def test_check_error_refuses(self):
        a, b = self._pair()
        ctr, tag = a.sign(A, B, 1, 1, b'x')
        with mock.patch.object(ui_sig, 'make_tag', side_effect=RuntimeError('hmac')):
            self.assertFalse(b.verify(A, B, 1, 1, ctr, b'x', tag))

    def test_new_key_resets_counters_remove_key(self):
        a, b = self._pair()
        a.sign(A, B, 1, 1, b'x')
        a.set_key(A, B, KEY)
        self.assertEqual(a.sign(A, B, 1, 1, b'x')[0], 1)
        a.remove_key(A, B)
        self.assertFalse(a.has_key(A, B))
        with self.assertRaises(ValueError):
            a.set_key(A, B, b'short')


if __name__ == '__main__':
    unittest.main()
