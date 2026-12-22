"""
    PRIO 65 D1 + D2c: station dump (core/diag/station_dump.py) and the periodic file popt_dump.jsonl.
"""
import json
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
from collections import deque
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from classes.CLbuffers import ListBuffer, ByteArrayBuffer
from core.diag import station_dump as sd


class _Conn:
    def __init__(self, my='MD1ABC', to='MD1XYZ-2', now=None):
        now = time.time() if now is None else now
        self.ch_index = 3
        self.port_id = 1
        self.my_call_str = my
        self.to_call_str = to
        self.digi_call = ''
        self.l3_state_id = 5
        self.is_incoming_conn = True
        self.is_link = False
        self.is_digi = False
        self.cli_type = 'NODE'
        self.vs, self.vr = 4, 2
        self.tx_buf_unACK = {1: b'frame-one', 2: b'frame-two'}
        self.parm_MaxFrame = 7
        self.tx_buf_2send = [b'a', b'b', b'c']
        self.tx_buf_ctl = []
        self.tx_buf_rawData = ByteArrayBuffer()
        self.tx_buf_rawData.buffer_write(b'payload secret text')
        self.rx_buf_rawData = bytearray(b'received secret text')
        self.t1 = now + 3.04
        self.t2 = 0
        self.t3 = now + 170
        self.n2, self.parm_N2 = 1, 20
        self.IRTT = 1234.56
        self.tx_byte_count, self.rx_byte_count = 100, 200
        self.tx_pack_count, self.rx_pack_count = 3, 4
        self.time_start = datetime.fromtimestamp(now) - timedelta(seconds=90)
        self.l2_end_reason = ''


class _BrokenConn(_Conn):
    @property
    def vs(self):
        raise RuntimeError('broken field')

    @vs.setter
    def vs(self, value):
        pass


def _port(port_id=1, conns=()):
    port = SimpleNamespace(port_id=port_id, portname='Test', port_typ='AXIP', device_is_running=True,
                           device_state='', device_retries=0, _unProto_buf=ListBuffer(), _digi_buf=ListBuffer(),
                           _group_hold=deque(), _conn_tasks=deque(),
                           _port_param=('192.0.2.9', 10093))   # must never be read
    port.connections = {i: c for i, c in enumerate(conns)}
    return port


def _handler(ports):
    return SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={p.port_id: p for p in ports}),
                           connection_manager=SimpleNamespace(l4_sessions={'x': object()}),
                           _core_tasker=SimpleNamespace(_tasker_q=ListBuffer()))


class TestSnapshot(unittest.TestCase):
    def test_conn_values(self):
        now = 1_000_000.0
        snap = sd.snapshot_conn(_Conn(now=now), now)
        self.assertEqual((snap['vs'], snap['vr'], snap['unack'], snap['maxframe']), (4, 2, 2, 7))
        self.assertEqual((snap['tx_2send'], snap['tx_raw_bytes']), (3, len(b'payload secret text')))
        self.assertEqual((snap['state'], snap['state_name']), (5, 'READY'))
        self.assertEqual((snap['t1_s'], snap['t2_s'], snap['t3_s']), (3.0, 0, 170.0))
        self.assertEqual((snap['n2'], snap['n2_max'], snap['up_s']), (1, 20, 90))

    def test_broken_field_is_unknown(self):
        conn = _BrokenConn()
        with self.assertRaises(RuntimeError):     # counter check: the field really raises
            getattr(conn, 'vs')
        snap = sd.snapshot_conn(conn)
        self.assertEqual(snap['vs'], '?')
        self.assertEqual(snap['vr'], 2)
        sd.format_text({'ports': [], 'conns': [snap]})       # '?' values format too

    def test_no_payload_no_host(self):
        snap = sd.snapshot_all(_handler([_port(conns=[_Conn()])]))
        text = json.dumps(snap) + sd.format_text(snap)
        for raw in ('secret', 'frame-one', '192.0.2.9', '10093'):
            self.assertNotIn(raw, text)

    def test_all_and_call_filter(self):
        handler = _handler([_port(1, [_Conn(to='MD1XYZ-2'), _Conn(to='MD1QQQ')]), _port(2)])
        snap = sd.snapshot_all(handler)
        self.assertEqual((len(snap['ports']), snap['conns_total'], snap['l4_sessions']), (2, 2, 1))
        self.assertEqual(snap['queues']['core_tasker'], 0)
        one = sd.snapshot_all(handler, call='md1xyz')     # without SSID, any case
        self.assertEqual([c['to'] for c in one['conns']], ['MD1XYZ-2'])
        self.assertIn('MD1XYZ-2', sd.format_text(one))

    def test_registered_queue(self):
        sd.register_queue('test_q', lambda: 5)
        sd.register_queue('test_bad', lambda: 1 / 0)
        try:
            snap = sd.snapshot_all(_handler([]))
        finally:
            sd.unregister_queue('test_q')
            sd.unregister_queue('test_bad')
        self.assertEqual((snap['queues']['test_q'], snap['queues']['test_bad']), (5, '?'))

    def test_port_buffer_stats(self):
        port = _port()
        self.assertEqual(sd.snapshot_port(port)['buffers'], {})          # port without buffer_stats()
        port.buffer_stats = lambda: {'tx_q': 4, 'unack': 2, 'host': '192.0.2.9', 'flag': True}
        self.assertEqual(sd.snapshot_port(port)['buffers'], {'tx_q': 4, 'unack': 2})   # numbers only
        port.buffer_stats = lambda: 1 / 0
        self.assertEqual(sd.snapshot_port(port)['buffers'], {})

    def test_conn_cap(self):
        with mock.patch.object(sd, 'CONN_MAX', 3):
            snap = sd.snapshot_all(_handler([_port(conns=[_Conn() for _ in range(5)])]))
        self.assertEqual((len(snap['conns']), snap['conns_total']), (3, 5))


class TestDumpFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, sd.DUMP_FILE)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_rotates_and_caps(self):
        dump = sd.DumpFile(self.path, max_bytes=400, files=2)
        try:
            for i in range(50):
                dump.write({'n': i, 'pad': 'x' * 100})
        finally:
            dump.close()
        names = sorted(os.listdir(self.dir))
        self.assertEqual(names, [sd.DUMP_FILE, sd.DUMP_FILE + '.1'])
        for name in names:
            self.assertLessEqual(os.path.getsize(os.path.join(self.dir, name)), 400 + 200)
        with open(self.path, encoding='utf-8') as f:
            last = [json.loads(line) for line in f][-1]
        self.assertEqual(last['n'], 49)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)


class TestPeriodic(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.file = sd.DumpFile(os.path.join(self.dir, sd.DUMP_FILE))
        self.now = [1000.0]
        self.cfg = [(False, 60)]

    def tearDown(self):
        self.file.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _dump(self, handler):
        return sd.PeriodicDump(handler, clock=lambda: self.now[0], cfg_fn=lambda: self.cfg[0], dump_file=self.file)

    def _lines(self):
        with open(self.file.path, encoding='utf-8') as f:
            return [json.loads(line) for line in f]

    def test_off_by_default(self):
        self.assertEqual(sd.dump_cfg()[0], False)
        from cfg.logger_config import getNew_logging_cfg, normalize_logging_cfg
        self.assertFalse(getNew_logging_cfg()['dump_on'])
        self.assertEqual(normalize_logging_cfg({'dump_min': 1})['dump_min'], 5)
        dump = self._dump(_handler([]))
        self.assertFalse(dump.tick())
        self.assertEqual(dump.runs, 0)

    def test_once_per_interval(self):
        dump = self._dump(_handler([_port(conns=[_Conn()])]))
        self.cfg[0] = (True, 60)
        self.assertTrue(dump.tick())        # first run right after switching on
        dump.join()
        self.now[0] += 59 * 60
        self.assertFalse(dump.tick())
        self.now[0] += 61
        self.assertTrue(dump.tick())
        dump.join()
        lines = self._lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]['conns'][0]['to'], 'MD1XYZ-2')

    def test_tick_never_waits_for_the_snapshot(self):
        gate = threading.Event()

        class _SlowPorts:
            def items(self):
                gate.wait(5)
                return []

        handler = _handler([])
        handler.port_manager.ax25_ports = _SlowPorts()
        dump = self._dump(handler)
        self.cfg[0] = (True, 5)
        t0 = time.monotonic()
        self.assertTrue(dump.tick())
        self.assertLess(time.monotonic() - t0, 1.0)     # snapshot runs in 'PoPT-Dump', not here
        self.now[0] += 10 * 60
        self.assertFalse(dump.tick())                   # run still going: no second thread
        gate.set()
        dump.join()
        self.assertEqual(dump.runs, 1)

    def test_write_error_is_logged_not_raised(self):
        broken = mock.Mock()
        broken.write.side_effect = OSError('disk full')
        dump = sd.PeriodicDump(_handler([]), clock=lambda: self.now[0], cfg_fn=lambda: (True, 60),
                               dump_file=broken)
        with self.assertLogs('PoPT', 'WARNING'):
            dump.run_once()
        self.assertEqual(dump.runs, 0)

    def test_core_tasker_hook(self):
        from core.core_tasker import PoPTCoreTasker
        tasker = PoPTCoreTasker.__new__(PoPTCoreTasker)
        tasker._popt_handler = _handler([])
        tasker._station_dump = None
        with mock.patch.object(sd, 'dump_cfg', return_value=(False, 60)):
            tasker._station_dump_task()
        self.assertIsInstance(tasker._station_dump, sd.PeriodicDump)


if __name__ == '__main__':
    unittest.main()


class SnapshotProcTest(unittest.TestCase):
    """ U3 live run: RSS/threads/files of the process in every dump (Linux /proc, else '?') """
    def test_reads_status_and_fds(self):
        d = tempfile.mkdtemp()
        try:
            status = os.path.join(d, 'status')
            with open(status, 'w', encoding='ascii') as f:
                f.write('Name:\tpython3\nVmHWM:\t  280000 kB\nVmRSS:\t  277612 kB\nThreads:\t16\n')
            fds = os.path.join(d, 'fd')
            os.mkdir(fds)
            for n in range(3):
                open(os.path.join(fds, str(n)), 'w').close()
            proc = sd.snapshot_proc(status, fds)
            self.assertEqual((proc['rss_kb'], proc['hwm_kb'], proc['threads'], proc['fds']), (277612, 280000, 16, 3))
            self.assertIsInstance(proc['py_threads'], int)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_no_proc_gives_unknown(self):
        proc = sd.snapshot_proc('/nonexistent/status', '/nonexistent/fd')
        self.assertEqual((proc['rss_kb'], proc['threads'], proc['fds']), ('?', '?', '?'))

    def test_in_snapshot_and_text(self):
        snap = sd.snapshot_all(None)
        self.assertIn('proc', snap)
        self.assertIn('Process: rss_kb=', sd.format_text(snap))
