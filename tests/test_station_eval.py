"""
    PRIO 65 D5: tools/station_eval.py reads popt_dump.jsonl and station_debug.log offline.
    The input lines are made with the real writers (station_dump.snapshot_conn/DumpFile,
    station_debug.format_line), so a format change on the writer side turns these tests red.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import station_eval  # noqa: E402

from core.diag import station_dump  # noqa: E402
from core.diag.station_debug import format_line  # noqa: E402

T0 = time.mktime(time.strptime('2026-12-22 10:00:00', '%Y-%m-%d %H:%M:%S'))


def fake_conn(**kw):
    base = dict(ch_index=1, port_id=0, my_call_str='MD1ABC', to_call_str='MD1XYZ-2', digi_call='',
                l3_state_id=5, is_incoming_conn=False, is_link=False, is_digi=False, cli_type='',
                vs=3, vr=2, tx_buf_unACK={1: b'x'}, parm_MaxFrame=4, tx_buf_2send=[b'a', b'b'], tx_buf_ctl=[],
                tx_buf_rawData=b'12345', t1=0, t2=0, t3=0, n2=1, parm_N2=20, IRTT=1500.0,
                tx_byte_count=100, rx_byte_count=50, tx_pack_count=3, rx_pack_count=2,
                time_start=datetime.now() - timedelta(seconds=30), l2_end_reason='')
    base.update(kw)
    return SimpleNamespace(**base)


def snap(ts, conns, port_running=True):
    return {'ts': ts, 'ver': 'x', 'conns_total': len(conns), 'l4_sessions': 0,
            'ports': [{'port': 0, 'name': 'KISS1', 'typ': 'KISSTCP', 'running': port_running, 'state': 'ok',
                       'retries': 0 if port_running else 2, 'conns': len(conns), 'unproto_q': 0, 'digi_q': 1,
                       'group_hold': 0, 'conn_tasks': 0, 'buffers': {'tx_q': 3}}],
            'conns': [station_dump.snapshot_conn(c, now=ts) for c in conns],
            'queues': {'core_tasker': 2}}


class StationEvalTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_eval_')
        self.dump = os.path.join(self.dir, station_eval.DUMP_FILE)
        self.debug = os.path.join(self.dir, station_eval.DEBUG_FILE)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_dump(self, snaps):
        f = station_dump.DumpFile(self.dump)
        try:
            for s in snaps:
                f.write(s)
        finally:
            f.close()

    def write_debug(self, events, path=None):
        with open(path or self.debug, 'a', encoding='utf-8') as f:
            for ev in events:
                f.write(format_line(ev) + '\n')

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = station_eval.main(['--logs', self.dir] + list(args))
        return rc, out.getvalue()

    # ---------------------------------------------------------------- dump
    def test_dump_maxima_and_deltas(self):
        self.write_dump([snap(T0, [fake_conn()]),
                         snap(T0 + 60, [fake_conn(tx_byte_count=400, rx_byte_count=80, n2=4, l3_state_id=7,
                                                  tx_buf_2send=[b'a'] * 6)], port_running=False)])
        res = station_eval.evaluate(station_eval.file_set(self.dump), [])
        self.assertEqual(res['dump']['samples'], 2)
        link = res['dump']['links']['P0 MD1ABC>MD1XYZ-2']
        self.assertEqual(link['samples'], 2)
        self.assertEqual(link['tx_bytes_delta'], 300)
        self.assertEqual(link['rx_bytes_delta'], 30)
        self.assertEqual(link['n2_max'], 4)
        self.assertEqual(link['tx_2send_max'], 6)
        self.assertEqual(link['states'], {'READY': 1, 'WAIT_F': 1})
        self.assertEqual(link['last_state'], 'WAIT_F')
        port = res['dump']['ports'][0]
        self.assertEqual((port['samples'], port['not_running'], port['retries_max']), (2, 1, 2))
        self.assertEqual(port['buffers_max'], {'tx_q': 3})
        self.assertEqual(res['dump']['queues'], {'core_tasker': 2})

    def test_failed_dump_fields_are_ignored(self):
        """ a field that failed to read is '?' in the dump: no maximum, no crash """
        s = snap(T0, [fake_conn()])
        s['conns'][0].update({'unack': '?', 'irtt': '?', 'tx_bytes': '?'})
        self.write_dump([s])
        link = station_eval.evaluate([self.dump], [])['dump']['links']['P0 MD1ABC>MD1XYZ-2']
        self.assertIsNone(link['unack_max'])
        self.assertIsNone(link['irtt_max'])
        self.assertIsNone(link['tx_bytes_delta'])

    def test_bad_lines_are_skipped(self):
        self.write_dump([snap(T0, [fake_conn()])])
        with open(self.dump, 'a', encoding='utf-8') as f:
            f.write('{not json\n["list"]\n{"ts": "x"}\n\n')
        with open(self.debug, 'w', encoding='utf-8') as f:
            f.write('garbage line\n')
        res = station_eval.evaluate([self.dump], [self.debug])
        self.assertEqual(res['dump']['samples'], 1)
        self.assertEqual(res['dump']['skipped'], 3)
        self.assertEqual(res['debug']['skipped'], 1)

    def test_rotated_files_oldest_first(self):
        self.write_dump([snap(T0 + 120, [fake_conn(tx_byte_count=900)])])
        with open(self.dump + '.1', 'w', encoding='utf-8') as f:
            f.write(json.dumps(snap(T0, [fake_conn(tx_byte_count=100)])) + '\n')
        paths = station_eval.file_set(self.dump)
        self.assertEqual(paths, [self.dump + '.1', self.dump])
        link = station_eval.evaluate(paths, [])['dump']['links']['P0 MD1ABC>MD1XYZ-2']
        self.assertEqual(link['tx_bytes_delta'], 800)

    def test_proc_trend_from_dump(self):
        snaps = []
        for i, rss in enumerate((210000, 240000, 277000)):
            s = snap(T0 + i * 3600, [fake_conn()])
            s['proc'] = {'rss_kb': rss, 'hwm_kb': rss, 'threads': 16, 'py_threads': 9, 'fds': 23}
            snaps.append(s)
        snaps[1]['proc']['fds'] = '?'
        self.write_dump(snaps)
        res = station_eval.evaluate([self.dump], [])
        self.assertEqual([r['rss_kb'] for r in res['dump']['proc']], [210000, 240000, 277000])
        self.assertIsNone(res['dump']['proc'][1]['fds'])
        text = station_eval.format_text(res)
        self.assertIn('RSS 210000 -> 277000 kB in 2.0 h (+33500 kB/h)', text)

    # ---------------------------------------------------------------- station debug
    def debug_events(self):
        tag = 'P0 MD1ABC>MD1XYZ-2'
        return [(T0 + 0.1, tag, 'state', {'old': 2, 'new': 5, 'state_name': 'S5Ready'}),
                (T0 + 1.0, tag, 'i_tx', {'ns': 0, 'len': 120}),
                (T0 + 1.5, tag, 'i_tx', {'ns': 1, 'len': 80}),
                (T0 + 5.0, tag, 't1_exp', {'n2': 1, 'unack': 2, 'state': 'READY'}),
                (T0 + 5.1, tag, 'state', {'old': 5, 'new': 7, 'state_name': 'S7WaitForFinal'}),
                (T0 + 6.0, tag, 'resend', {'count': 2}),
                (T0 + 7.0, tag, 'rej_rx', {'nr': 1}),
                (T0 + 30.0, tag, 'n2_fail', {'n2': 20}),
                (T0 + 2.0, 'P1 MD1ABC>MD1QQQ', 'i_rx', {'ns': 0, 'len': 10})]

    def test_debug_counts_and_severity(self):
        self.write_debug(self.debug_events())
        res = station_eval.evaluate([], [self.debug])
        self.assertEqual(res['debug']['lines'], 9)
        lk = res['debug']['links']['P0 MD1ABC>MD1XYZ-2']
        self.assertEqual(lk['events'], {'state': 2, 'i_tx': 2, 't1_exp': 1, 'resend': 1, 'rej_rx': 1, 'n2_fail': 1})
        self.assertEqual(lk['severity'], {'alarm': 1, 'warn': 3, 'info': 4})
        self.assertEqual(lk['states'], ['S5Ready', 'S7WaitForFinal'])
        self.assertEqual(lk['i_tx_bytes'], 200)
        self.assertEqual(res['debug']['links']['P1 MD1ABC>MD1QQQ']['i_rx_bytes'], 10)
        self.assertEqual(lk['i_tx_bytes'], 200)
        self.assertEqual(lk['n2_max'], 20)
        self.assertEqual(lk['resend_ratio'], 0.5)
        self.assertEqual(set(res['debug']['links']), {'P0 MD1ABC>MD1XYZ-2', 'P1 MD1ABC>MD1QQQ'})

    def test_call_filter_with_and_without_ssid(self):
        self.write_debug(self.debug_events())
        self.write_dump([snap(T0, [fake_conn(), fake_conn(to_call_str='MD1QQQ', ch_index=2)])])
        res = station_eval.evaluate([self.dump], [self.debug], call='md1xyz')
        self.assertEqual(set(res['debug']['links']), {'P0 MD1ABC>MD1XYZ-2'})
        self.assertEqual(set(res['dump']['links']), {'P0 MD1ABC>MD1XYZ-2'})
        res = station_eval.evaluate([self.dump], [self.debug], call='MD1XYZ-3')
        self.assertEqual(res['debug']['links'], {})
        self.assertEqual(res['dump']['links'], {})

    def test_time_range(self):
        self.write_debug(self.debug_events())
        res = station_eval.evaluate([], [self.debug], since=T0 + 4, until=T0 + 10)
        self.assertEqual(res['debug']['lines'], 4)

    def test_unsafe_values_are_dropped(self):
        """ a hand-edited or foreign line: a value that is no number/plain name never reaches the output """
        with open(self.debug, 'w', encoding='utf-8') as f:
            f.write('2026-12-22 10:00:01.000 P0 MD1ABC>MD1XYZ t1_exp n2=2 via=192.0.2.7 path=/dev/x\n')
            f.write('2026-12-22 10:00:02.000 P0 MD1ABC>MD1XYZ state new=5 state_name=192.0.2.7\n')
            f.write('2026-12-22 10:00:03.000 P0 MD1ABC>MD1XYZ state new=7 state_name=/dev/x\n')
        res = station_eval.evaluate([], [self.debug])
        self.assertEqual(res['debug']['links']['P0 MD1ABC>MD1XYZ']['n2_max'], 2)
        self.assertEqual(res['debug']['links']['P0 MD1ABC>MD1XYZ']['states'], [5, 7])     # falls back to the index
        out = station_eval.format_text(res) + station_eval.to_json(res)
        self.assertNotIn('192.0.2.7', out)
        self.assertNotIn('/dev/x', out)

    # ---------------------------------------------------------------- CLI
    def test_main_text_and_json(self):
        self.write_dump([snap(T0, [fake_conn()])])
        self.write_debug(self.debug_events())
        rc, text = self.run_main()
        self.assertEqual(rc, 0)
        self.assertIn('Dump: 1 samples', text)
        self.assertIn('P0 MD1ABC>MD1XYZ-2', text)
        self.assertIn('alarm=1 warn=3 info=4', text)
        self.assertIn('states: S5Ready > S7WaitForFinal', text)
        rc, out = self.run_main('--json', '--call', 'MD1QQQ')
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data['call'], 'MD1QQQ')
        self.assertEqual(list(data['debug']['links']), ['P1 MD1ABC>MD1QQQ'])

    def test_main_no_files_and_bad_time(self):
        rc, text = self.run_main()
        self.assertEqual(rc, 0)
        self.assertIn('Nothing found', text)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, _ = self.run_main('--since', 'yesterday')
        self.assertEqual(rc, 2)


MAIN_LOG = """$$$$$$$\\   $$$$$$\\     $$$$$$$\\ $$$$$$$$|
2026-12-22 03:51:43.100 INFO     [MainThread] PoPT port_manager:88: PortManager: Port 2 disabled.
2026-12-22 04:01:13.200 WARNING  [MainThread] PoPT core_tasker:134: Core-Tasker: overload, loop took 3.61 s, last task=_mh_task, done=4, still queued=6
2026-12-22 04:01:13.201 WARNING  [MainThread] PoPT guiMain_Tasker:90: PH-Tasker: overload, core task took 3.61 s
2026-12-22 04:16:04.000 WARNING  [MainThread] PoPT core_tasker:134: Core-Tasker: overload, loop took 5.75 s, last task=_mh_task, done=2, still queued=6 (+1 suppressed in 60 s)
2026-12-22 05:02:00.000 WARNING  [PoPT-Port1] PoPT device_reopen:50: Port 1: KISS TCP to 192.0.2.7:10093 lost, pass=geheim1
2026-12-22 05:03:00.000 ERROR    [PoPT-Port1] PoPT ax25PortHandler.tx:77: Port 1: send failed MD1ABC-3 0x1f
Traceback (most recent call last):
  File "x.py", line 1, in <module>
ValueError: boom
2026-12-22 05:04:00.000 INFO     [MainThread] PoPT core_tasker:200: Core-Tasker: Autosave all Data
garbage
"""


class MainLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_eval_main_')
        self.path = os.path.join(self.dir, 'popt261222-0351.log')
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(MAIN_LOG)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_counts_hours_overload(self):
        main = station_eval.read_main([self.path])
        self.assertEqual(main['levels'], {'INFO': 2, 'WARNING': 4, 'ERROR': 1})
        self.assertEqual((main['starts'], main['tracebacks']), (1, 1))
        self.assertEqual(main['hours'], {'2026-12-22 04': {'WARNING': 3}, '2026-12-22 05': {'WARNING': 1, 'ERROR': 1}})
        od = main['overload']
        self.assertEqual((od['count'], od['max_s']), (2, 5.75))
        self.assertEqual(od['by_task']['_mh_task'], {'count': 2, 'max_s': 5.75, 'sum_s': 9.36})
        self.assertIn('ax25PortHandler: Port N: send failed <CALL> <HEX>', main['patterns']['ERROR'])

    def test_overload_slowest_format(self):
        """ R42 (LOGS>CORE-9): 'slowest=<name> <s> s' counts the task's own time; first-round INFO lines apart """
        with open(self.path, 'a', encoding='utf-8') as f:
            f.write('2026-12-22 06:00:00.100 INFO     [core_tasker] PoPT core_tasker:160: Core-Tasker: overload, '
                    'loop took 0.55 s, slowest=PoPTCoreTasker._1sec_task 0.41 s, done=22, still queued=0 '
                    '(first round after start)\n'
                    '2026-12-22 06:10:00.100 WARNING  [core_tasker] PoPT core_tasker:160: Core-Tasker: overload, '
                    'loop took 2.72 s, slowest=PoPTCoreTasker._mh_task 2.5 s, done=3, still queued=4\n')
        od = station_eval.read_main([self.path])['overload']
        self.assertEqual((od['count'], od['max_s'], od['first']), (4, 5.75, 1))
        self.assertEqual(od['by_task']['PoPTCoreTasker._mh_task'], {'count': 1, 'max_s': 2.5, 'sum_s': 2.5})
        self.assertEqual(od['by_task']['PoPTCoreTasker._1sec_task']['max_s'], 0.41)
        self.assertEqual(od['by_task']['_mh_task']['count'], 2)                    # old 'last task=' lines
        out = station_eval.format_text(station_eval.evaluate([], [], main_paths=[self.path]))
        self.assertIn('1 in the first round after start', out)

    def test_no_ip_password_or_call_in_output(self):
        res = station_eval.evaluate([], [], main_paths=[self.path])
        out = station_eval.format_text(res) + station_eval.to_json(res)
        for raw in ('192.0.2.7', '10093', 'geheim1', 'MD1ABC'):
            self.assertNotIn(raw, out)
        self.assertIn('KISS TCP to <IP> lost, pass=<...>', out)

    def test_main_log_set_and_cli(self):
        open(os.path.join(self.dir, 'bbs261222.log'), 'w').close()
        self.assertEqual(station_eval.main_log_set(self.dir), [self.path])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = station_eval.main(['--logs', self.dir, '--main'])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn('Main log: 1 file(s), 7 lines, starts 1, tracebacks 1', text)
        self.assertIn('_mh_task', text)
        self.assertNotIn('Nothing found', text)

    def test_since_until_by_hour(self):
        main = station_eval.read_main([self.path], since=station_eval.parse_time('2026-12-22 05:00'))
        self.assertEqual(main['levels'], {'WARNING': 1, 'ERROR': 1, 'INFO': 1})
        self.assertEqual(main['tracebacks'], 1)


if __name__ == '__main__':
    unittest.main()
