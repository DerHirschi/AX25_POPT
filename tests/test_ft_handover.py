"""ft_handover.handover(): PRP objects over UI into data/prp_ui_in/<SENDER>/ (prp.md appendix C.10,
PRP>FILETRANSFER-4). Temporary directories only; the FT history is replaced. Calls MD<n>xxx, invented.
"""
import os
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft import ft_handover as fh

MIB = 1024 * 1024


class TestHandover(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = os.path.join(self.tmp.name, 'prp_ui_in')
        self.hist = []
        for p in (mock.patch.object(fh, 'IN_DIR', self.base),
                  mock.patch.object(fh, '_limits', lambda: (self.in_max, self.in_max_sender)),
                  mock.patch.object(fh, '_min_free', lambda: 0),
                  mock.patch('ax25.ax25_ft.ft_history.record_entry',
                             lambda *a, **kw: self.hist.append((a, kw)))):
            p.start()
            self.addCleanup(p.stop)
        self.in_max, self.in_max_sender = 200 * MIB, 20 * MIB

    def tearDown(self):
        self.tmp.cleanup()

    def files(self, sender='MD1AAA'):
        d = os.path.join(self.base, sender)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_stored_with_time(self):
        mtime = int(time.time()) - 86400
        self.assertTrue(fh.handover('MD1AAA', 'wetter.txt', b'sonnig', True, mtime))
        path = os.path.join(self.base, 'MD1AAA', 'wetter.txt')
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), b'sonnig')
        self.assertEqual(int(os.path.getmtime(path)), mtime)
        (args, _kw), = self.hist
        self.assertEqual(args[0], 'MD1AAA')
        self.assertEqual(args[-1], '')                                     # verified: no mark

    def test_future_or_bad_mtime_is_now(self):
        for mtime in (int(time.time()) + 86400, None, 'x', -5):
            with self.subTest(mtime=mtime):
                self.assertTrue(fh.handover('MD1AAA', 'a.txt', b'1', True, mtime))
        for name in self.files():
            self.assertLess(abs(os.path.getmtime(os.path.join(self.base, 'MD1AAA', name)) - time.time()), 60)

    def test_ssid_and_case(self):
        self.assertTrue(fh.handover('md2bbb-7', 'x.bin', b'1', True, None))
        self.assertEqual(self.files('MD2BBB'), ['x.bin'])

    def test_bad_sender_refused(self):
        for sender in ('', '../MD1AAA', 'MD1/AAA', 'MD1AAA\x00', 'x' * 20, None):
            with self.subTest(sender=sender):
                self.assertFalse(fh.handover(sender, 'a.txt', b'1', True, None))
        self.assertFalse(os.path.isdir(self.base) and any(
            n not in ('MD1AAA',) for n in os.listdir(self.base)))

    def test_names_sanitized_never_overwritten(self):
        self.assertTrue(fh.handover('MD1AAA', '../../etc/passwd', b'1', True, None))
        self.assertTrue(fh.handover('MD1AAA', 'passwd', b'2', True, None))
        self.assertTrue(fh.handover('MD1AAA', '', b'3', True, None))
        names = self.files()
        self.assertIn('passwd', names)
        self.assertIn('passwd_1', names)
        self.assertEqual(len(names), 3)
        with open(os.path.join(self.base, 'MD1AAA', 'passwd'), 'rb') as f:
            self.assertEqual(f.read(), b'1')

    def test_unverified_only_marked(self):
        self.assertTrue(fh.handover('MD1AAA', 'bake.txt', b'1', False, None))
        self.assertEqual(self.files(), ['bake.txt'])
        (args, _kw), = self.hist
        self.assertEqual(args[-1], 'unverified')
        self.assertFalse(args[-2])

    def test_budget_per_sender(self):
        self.in_max_sender = 1 * MIB
        self.assertTrue(fh.handover('MD1AAA', 'a', b'x' * (MIB - 10), True, None))
        self.assertFalse(fh.handover('MD1AAA', 'b', b'x' * 20, True, None))
        self.assertTrue(fh.handover('MD2BBB', 'b', b'x' * 20, True, None))      # another sender
        self.assertEqual(self.files(), ['a'])

    def test_budget_folder(self):
        self.in_max = 1 * MIB
        self.assertTrue(fh.handover('MD1AAA', 'a', b'x' * (MIB - 10), True, None))
        self.assertFalse(fh.handover('MD2BBB', 'b', b'x' * 20, True, None))
        self.assertEqual(self.files('MD2BBB'), [])

    def test_min_free(self):
        with mock.patch.object(fh, '_min_free', lambda: 1 << 62):
            self.assertFalse(fh.handover('MD1AAA', 'a', b'1', True, None))
        self.assertEqual(self.files(), [])

    def test_linked_folder_refused(self):
        os.makedirs(self.base)
        target = os.path.join(self.tmp.name, 'elsewhere')
        os.makedirs(target)
        os.symlink(target, os.path.join(self.base, 'MD1AAA'))
        self.assertFalse(fh.handover('MD1AAA', 'a', b'1', True, None))
        self.assertEqual(os.listdir(target), [])

    def test_write_error_leaves_nothing(self):
        with mock.patch.object(fh.os, 'fsync', side_effect=OSError('disk full')):
            self.assertFalse(fh.handover('MD1AAA', 'a', b'1', True, None))
        self.assertEqual(self.files(), [])

    def test_never_raises(self):
        with mock.patch.object(fh, '_handover', side_effect=RuntimeError('x')):
            self.assertFalse(fh.handover('MD1AAA', 'a', b'1', True, None))
        self.assertFalse(fh.handover('MD1AAA', 'a', None, True, None))


class TestLimitsAndHistory(unittest.TestCase):

    def test_limits_fall_back(self):
        with mock.patch.dict('sys.modules', {'prp.prp_ui.obj_cfg': None}):
            self.assertEqual(fh._limits(), (fh.IN_MAX, fh.IN_MAX_SENDER))

    def test_history_entry(self):
        from ax25.ax25_ft import ft_history
        with tempfile.TemporaryDirectory() as d:
            ft_history.use_file(os.path.join(d, 'h.json'))
            try:
                ft_history.record_entry('MD1AAA', 'a.txt', 'PRP-UI', 5, os.path.join(d, 'a.txt'), False,
                                        'unverified')
                e = ft_history.entries()[0]
                self.assertEqual((e['call'], e['proto'], e['result'], e['reason'], e['dir']),
                                 ('MD1AAA', 'PRP-UI', 'DONE', 'unverified', 'RX'))
                ft_history.flush()
            finally:
                ft_history.use_file(ft_history.HISTORY_FILE)


if __name__ == '__main__':
    unittest.main()
