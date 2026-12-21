"""
History of file transfers (DEV-FileTransfer S6, ax25/ax25_ft/ft_history.py): one entry per transfer with its
result, limits history_max / history_days, a damaged file. Temp files only, call signs MD<n>xxx.
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_ft import ft_history
from ft_loopback import ft_env
from test_ft_didadit import PrepLoopback

DATA = bytes(range(256)) * 4


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_histt_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def send(self, proto='Yapp', **cfg):
        lb = PrepLoopback(pac_len=128)
        lb.start_tx(self.src, proto)
        self.assertTrue(lb.run(20000))
        return lb

    def test_entries_of_both_sides(self):
        with ft_env(self.dl):
            self.send('Yapp')
            got = ft_history.entries()
        self.assertEqual(sorted(e['dir'] for e in got), ['RX', 'TX'])
        rx = [e for e in got if e['dir'] == 'RX'][0]
        tx = [e for e in got if e['dir'] == 'TX'][0]
        self.assertEqual((rx['call'], rx['direct'], rx['name'], rx['size'], rx['bytes'], rx['result']),
                         ('MD1TX', True, 'src.bin', len(DATA), len(DATA), 'DONE'))
        self.assertEqual(os.path.basename(rx['path']), 'src.bin')
        self.assertEqual((tx['call'], tx['result'], tx['proto'], tx['path']), ('MD2RX', 'DONE', 'Yapp', ''))

    def test_refused_with_reason(self):
        with ft_env(self.dl, rx_policy='never'):
            self.send('AutoBin')
            rx = [e for e in ft_history.entries() if e['dir'] == 'RX'][0]
        self.assertEqual(rx['result'], 'REFUSED')
        self.assertTrue(rx['reason'])
        self.assertEqual(rx['path'], '')

    def test_saved_and_loaded(self):
        with ft_env(self.dl):
            self.send('DIDADIT')
            path = ft_history._path
            self.assertTrue(ft_history.flush())         # written by the background writer (R22c NIT-2)
            with open(path, encoding='utf-8') as fh:
                saved = json.load(fh)
            self.assertEqual(len(saved), 2)
            ft_history._entries = None          # as after a restart
            self.assertEqual(len(ft_history.entries()), 2)
            ft_history.clear()
            self.assertEqual(ft_history.entries(), [])

    def test_limits(self):
        with ft_env(self.dl, history_max=10, history_days=1):
            old = dict(time=time.time() - 2 * 86400, dir='RX', name='old')
            with open(ft_history._path, 'w', encoding='utf-8') as fh:
                json.dump([old] + [dict(time=time.time(), dir='RX', name=f"f{i}") for i in range(15)], fh)
            ft_history._entries = None
            got = ft_history.entries()
            self.assertEqual(len(got), 10)
            self.assertEqual(got[0]['name'], 'f14')            # newest first
            self.assertNotIn('old', [e['name'] for e in got])

    def test_damaged_file_and_errors_never_raise(self):
        with ft_env(self.dl):
            with open(ft_history._path, 'w', encoding='utf-8') as fh:
                fh.write('{kaputt')
            ft_history._entries = None
            self.assertEqual(ft_history.entries(), [])
            with mock.patch.object(ft_history, '_entry', side_effect=RuntimeError('x')):
                ft_history.record(object())         # logged, not raised
            self.send('Yapp')
            self.assertEqual(len(ft_history.entries()), 2)

    def test_written_in_the_background(self):
        # R22c NIT-2: the port thread only hands a copy over; JSON and disk happen in the writer thread
        with ft_env(self.dl), mock.patch.object(ft_history, '_get_writer') as gw:
            self.send('Yapp')
            calls = gw.return_value.submit_producer.call_args_list
            self.assertEqual(len(calls), 2)                     # one per transfer (RX and TX)
            path, produce = calls[-1][0]
            self.assertEqual(path, ft_history._path)
            self.assertFalse(os.path.exists(path))              # nothing written in this thread
            self.assertEqual(len(json.loads(produce().decode('utf-8'))), 2)

    def test_long_path_kept_whole(self):
        # R22c NIT-3: 'show file' needs the whole path; a path too long to keep is dropped, never cut
        deep = os.path.join(self.base, *(['d' * 60] * 5))
        self.assertGreater(len(deep), ft_history.MAX_FIELD)
        self.assertEqual(ft_history._path_text(deep), deep)
        self.assertEqual(ft_history._path_text('/x' * 3000), '')
        self.assertEqual(ft_history._path_text('/tmp/a\x1b[31m'), '')
        dl = os.path.join(deep, 'dl')
        os.makedirs(dl)
        with ft_env(dl):
            self.send('Yapp')
            rx = [e for e in ft_history.entries() if e['dir'] == 'RX'][0]
        self.assertEqual(rx['path'], os.path.join(dl, 'src.bin'))

    def test_peer_text_is_cleaned(self):
        with ft_env(self.dl):
            lb = PrepLoopback(pac_len=128)
            lb.rx.to_call_str = 'MD1TX\x1b[31m' + 'X' * 500
            lb.start_tx(self.src, 'Yapp')
            self.assertTrue(lb.run(20000))
            rx = [e for e in ft_history.entries() if e['dir'] == 'RX'][0]
        self.assertNotIn('\x1b', rx['call'])
        self.assertLessEqual(len(rx['call']), ft_history.MAX_FIELD)


if __name__ == '__main__':
    unittest.main()
