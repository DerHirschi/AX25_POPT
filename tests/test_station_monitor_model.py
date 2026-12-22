"""
    PRIO 65 D4a: Tk-free station monitor model (gui/station_monitor/model.py).
"""
import json
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest

from gui.station_monitor import model as M


def _frame(frm='MD1ABC', to='MD1XYZ-2', via=(), ctl='I', port=1, n=0):
    return {'from_call_str': frm, 'to_call_str': to, 'via_calls_str': list(via), 'ctl_flag': ctl,
            'ctl_pid': ctl in ('I', 'UI'), 'pid_hex': '0xf0', 'n': n, 'tx': False,
            'port_conf': {'parm_PortNr': port, 'parm_PortName': 'Test', 'parm_PortParm': ('192.0.2.9', 10093),
                          'parm_big': 'x' * 1000}}


class TestModel(unittest.TestCase):
    def test_tk_free(self):
        # the gui package itself loads matplotlib/Tk, the model module must not use Tk on its own
        with open(M.__file__, encoding='utf-8') as f:
            src = f.read()
        self.assertNotRegex(src, r'(?m)^\s*(import|from)\s+tkinter')

    def test_station_frames_only_any_ssid_and_via(self):
        model = M.StationMonitorModel('md1xyz')
        n = model.feed([_frame(), _frame('MD1XYZ', 'MD1ABC'), _frame('MD1AAA', 'MD1BBB', via=['MD1XYZ-7']),
                        _frame('MD1AAA', 'MD1BBB'), 'junk', None])
        self.assertEqual(n, 3)
        self.assertEqual(len(model.take_new()), 3)
        self.assertEqual(model.take_new(), [])

    def test_ssid_given_matches_only_that_ssid(self):
        model = M.StationMonitorModel('MD1XYZ-2')
        self.assertEqual(model.feed([_frame(to='MD1XYZ-2'), _frame(to='MD1XYZ-3'), _frame(to='MD1XYZ')]), 1)

    def test_no_wildcards_from_the_call(self):
        model = M.StationMonitorModel('MD1*')
        self.assertEqual(model.call, 'MD1')
        self.assertEqual(model.feed([_frame(to='MD1XYZ')]), 0)
        with self.assertRaises(ValueError):
            M.StationMonitorModel('*?')

    def test_ring_is_capped_and_slim(self):
        model = M.StationMonitorModel('MD1XYZ', ring_max=5)
        model.feed([_frame(n=i) for i in range(12)])
        self.assertEqual(len(model), 5)
        frames = model.take_new()
        self.assertEqual([f['n'] for f in frames], [7, 8, 9, 10, 11])
        self.assertEqual(frames[0]['port_conf'], {'parm_PortNr': 1, 'parm_PortName': 'Test'})
        self.assertNotIn('192.0.2.9', json.dumps(frames))

    def test_feed_does_not_change_the_main_monitor_frame(self):
        frame = _frame()
        M.StationMonitorModel('MD1XYZ').feed([frame])
        self.assertIn('parm_big', frame['port_conf'])      # counter check: the main monitor keeps its dict

    def test_pause_keeps_the_ring_and_the_waiting_frames(self):
        model = M.StationMonitorModel('MD1XYZ')
        model.set_paused(True)
        model.feed([_frame(n=1), _frame(n=2)])
        self.assertEqual(model.take_new(), [])
        self.assertEqual(len(model), 2)
        model.set_paused(False)
        self.assertEqual([f['n'] for f in model.take_new()], [1, 2])

    def test_take_new_in_portions(self):
        model = M.StationMonitorModel('MD1XYZ')
        model.feed([_frame(n=i) for i in range(7)])
        self.assertEqual(len(model.take_new(max_n=5)), 5)
        self.assertEqual(len(model.take_new(max_n=5)), 2)

    def test_types(self):
        model = M.StationMonitorModel('MD1XYZ')
        model.feed([_frame(ctl=c) for c in ('I', 'RR', 'REJ', 'SABM', 'UA', 'UI')])
        model.take_new()
        self.assertEqual(len(model.shown()), 6)
        self.assertEqual(model.set_types('IS'), 'IS')
        self.assertEqual([f['ctl_flag'] for f in model.shown()], ['I', 'RR', 'REJ'])
        model.set_types('U')
        self.assertEqual([f['ctl_flag'] for f in model.shown()], ['SABM', 'UA', 'UI'])
        self.assertEqual(model.set_types(['rej', 'bogus']), ['REJ'])
        self.assertEqual([f['ctl_flag'] for f in model.shown()], ['REJ'])
        self.assertEqual(model.set_types([]), 'all')
        model.feed([_frame(ctl='RR')])
        self.assertEqual([f['ctl_flag'] for f in model.take_new()], ['RR'])

    def test_clear(self):
        model = M.StationMonitorModel('MD1XYZ')
        model.feed([_frame()])
        model.clear()
        self.assertEqual((len(model), model.take_new(), model.received), (0, [], 0))


class TestSidePanel(unittest.TestCase):
    def test_blocks(self):
        snap = {'conns': [{'ch': 3, 'port': 1, 'state_name': 'READY', 'my': 'MD1ABC', 'to': 'MD1XYZ-2', 'digi': '',
                           'vs': 4, 'vr': 2, 'unack': 2, 'maxframe': 7, 'tx_2send': 3, 'tx_raw_bytes': 512,
                           't1_s': 3.0, 't3_s': 170.0, 'n2': 1, 'n2_max': 20, 'irtt': 1234.6,
                           'tx_bytes': 100, 'rx_bytes': 200, 'up_s': 90}]}
        text = M.side_text(snap)
        for part in ('Ch 3', 'READY', 'UnAck 2/7', 'T1 3.0 s', 'N2 1/20', 'up 00:01:30'):
            self.assertIn(part, text)

    def test_unknown_and_empty(self):
        self.assertEqual(M.side_text(None), '…')
        self.assertEqual(M.side_text({'conns': []}), '-')
        text = M.side_text({'conns': [{'vs': '?', 't1_s': '?', 'up_s': '?'}]})
        self.assertIn('VS ?', text)
        self.assertIn('up ?', text)


class TestPoller(unittest.TestCase):
    def test_one_thread_at_a_time(self):
        gate = threading.Event()
        calls = []

        def slow(handler, call=''):
            calls.append(call)
            gate.wait(5)
            return {'conns': [], 'call': call}

        poller = M.SnapshotPoller(object(), 'md1xyz', snapshot_fn=slow)
        t0 = time.monotonic()
        self.assertTrue(poller.poll())
        self.assertLess(time.monotonic() - t0, 1.0)     # the Tk tick does not wait
        self.assertFalse(poller.poll())                 # still busy: no second thread (DEV-GUI a)
        gate.set()
        for _ in range(100):
            if not poller.busy:
                break
            time.sleep(0.02)
        self.assertEqual(calls, ['MD1XYZ'])
        self.assertEqual(poller.latest['call'], 'MD1XYZ')
        self.assertTrue(poller.poll())

    def test_error_keeps_last(self):
        poller = M.SnapshotPoller(object(), 'MD1XYZ', snapshot_fn=lambda h, call='': 1 / 0)
        poller.latest = {'old': 1}
        poller._run()
        self.assertEqual((poller.latest, poller.errors, poller.busy), ({'old': 1}, 1, False))


class TestSaveDump(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_file_name(self):
        name = M.dump_file_name('md1x*z-2', now=0, directory=self.dir)
        self.assertTrue(os.path.basename(name).startswith('popt_dump_MD1XZ-2_'))
        self.assertTrue(name.endswith('.json'))

    def test_save_and_error(self):
        got = []
        th = M.save_station_dump(object(), 'MD1XYZ', done=lambda p, e: got.append((p, e)), directory=self.dir,
                                 snapshot_fn=lambda h, call='': {'call': call, 'conns': []})
        th.join(5)
        path, error = got[0]
        self.assertEqual(error, '')
        with open(path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['call'], 'MD1XYZ')
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        got.clear()
        th = M.save_station_dump(object(), 'MD1XYZ', done=lambda p, e: got.append((p, e)), directory=self.dir,
                                 snapshot_fn=lambda h, call='': 1 / 0)
        th.join(5)
        self.assertIn('ZeroDivisionError', got[0][1])


if __name__ == '__main__':
    unittest.main()
