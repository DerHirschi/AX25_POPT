"""
PACSAT stage 3, developer tests (doc/protokolle/PACSAT_BROADCAST.md 3.6): what the Testwache contract
(tests/test_proto_pacsat_tx.py) leaves open - directory frames [PB-28], send window, file ids kept and renewed,
flood report, hole gap, a PFH longer than one piece, start requests, and the round trip into our own receiver.
"""
import os
import tempfile
import time
import unittest

from ax25.ax25_ft.pacsat import pb_frame, pb_tx, pfh as pfh_mod
from ax25.ax25_ft.pacsat.pb_rx import make_receiver

try:
    from tests import pacsat_ref as ref
    from tests.pacsat_spec_adapter import FakeClock, SendLog
except ImportError:
    import pacsat_ref as ref
    from pacsat_spec_adapter import FakeClock, SendLog

MYCALL = 'MD1XYZ'
ON = {'pb_tx_enabled': True, 'pb_tx_ports': ['0']}


class _Base(unittest.TestCase):
    PACLEN = 128

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='popt_pbtx_')
        self.addCleanup(tmp.cleanup)
        self.data = os.path.join(tmp.name, 'data')
        self.out = os.path.join(self.data, 'ft_pacsat', 'out')
        os.makedirs(self.out)
        self.clock = FakeClock()
        self.sent = SendLog()

    def put(self, name, body, mtime=None):
        path = os.path.join(self.out, name)
        with open(path, 'wb') as fh:
            fh.write(body)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def server(self, paclen=None, **cfg):
        return pb_tx.make_server(dict(ON, **cfg), self.clock, self.sent, self.data, mycall=MYCALL,
                                 paclen={'0': paclen or self.PACLEN}, baud={'0': 9600}, maxframe={'0': 4})

    def run_for(self, srv, seconds):
        for _ in range(int(seconds)):
            self.clock.advance(1)
            srv.housekeeping()

    def file_frames(self):
        return [ref.decode_broadcast(info)[2] for dest, pid, info, port, digis in self.sent.frames if pid == 0xBB]

    def dir_frames(self):
        return [info for dest, pid, info, port, digis in self.sent.frames if pid == 0xBD]


class DirectoryTest(_Base):
    def test_off_by_default_no_dir_frames(self):
        self.put('a.txt', b'a' * 500)
        srv = self.server()
        self.run_for(srv, 300)
        self.assertTrue(self.file_frames())
        self.assertEqual(self.dir_frames(), [])

    def test_dir_frame_before_each_rotation(self):
        self.put('a.txt', b'a' * 300, mtime=1000)
        self.put('b.txt', b'b' * 300, mtime=2000)
        srv = self.server(paclen=256, pb_tx_dir=True)     # entry = 17 + PFH (with SHA-256 ~113) + 2 bytes
        self.run_for(srv, 600)
        dirs = self.dir_frames()
        self.assertTrue(dirs)
        for info in dirs:
            self.assertEqual(pb_frame.check_crc(info), '')
            entry, reason = pb_frame.parse_dir(info)
            self.assertEqual(reason, '')
            self.assertEqual(entry.flags & 0x20, 0x20)
            self.assertEqual((entry.offset, entry.t_old), (0, entry.t_new))
            self.assertEqual(entry.data[:2], pfh_mod.MAGIC)
            self.assertNotEqual(entry.data[-3:], pfh_mod.END_ITEM, 'PFH without its end item (2.6)')
        newest = {pb_frame.parse_dir(i)[0].file_id for i in dirs if pb_frame.parse_dir(i)[0].flags & 0x40}
        self.assertEqual(len(newest), 1, 'one newest file')
        # in the frame stream each dir frame comes right before a piece at offset 0 of the same file
        stream = self.sent.frames
        for n, (dest, pid, info, port, digis) in enumerate(stream[:-1]):
            if pid == 0xBD:
                nxt = ref.decode_broadcast(stream[n + 1][2])[2]
                self.assertEqual((nxt['file_id'], nxt['offset']), (pb_frame.parse_dir(info)[0].file_id, 0))

    def test_no_dir_frame_before_a_pfh_repeat(self):
        self.put('a.txt', b'a' * 5000)
        srv = self.server(paclen=256, pb_tx_dir=True, pb_tx_pfh_every=4)
        self.run_for(srv, 600)
        frames = self.file_frames()
        zeros = [f for f in frames if f['offset'] == 0]
        size = max(f['offset'] + len(f['data']) for f in frames)     # PFH + body
        rotations = 1 + sum(1 for a, b in zip(frames, frames[1:])
                            if b['offset'] == 0 and a['offset'] + len(a['data']) == size)
        self.assertGreater(len(zeros), rotations, 'PFH repeats inside a rotation')
        self.assertEqual(len(self.dir_frames()), rotations, 'a directory frame only when a rotation starts')

    def test_short_paclen_sends_a_shorter_pfh(self):
        """ R71 (Testwache hint 1): at PACLEN 128 PoPT's own PFH (with SHA-256 0x8050) does not fit 128 - 19 bytes;
        the entry carries the same file's PFH without 0x8050 (and without 0x26 when that is still too long), a
        valid PFH with the right body size, header checksum of its own """
        from ax25.ax25_ft.pacsat import pb_rx
        cases = (('a.txt', 128, {pfh_mod.ID_USER_NAME}), ('n' * 60 + '.txt', 128, set()),
                 ('a.txt', 256, {pfh_mod.ID_USER_NAME, pfh_mod.ID_POPT_SHA256}))
        for name, paclen, has in cases:
            with self.subTest(name=name[:12], paclen=paclen):
                self.setUp()
                self.put(name, b'a' * 300)
                srv = self.server(paclen=paclen, pb_tx_dir=True)
                self.run_for(srv, 300)
                dirs = self.dir_frames()
                self.assertTrue(dirs, srv.counters())
                self.assertNotIn('dir_too_big', srv.counters())
                entry, reason = pb_frame.parse_dir(dirs[0])
                self.assertEqual(reason, '')
                self.assertLessEqual(len(dirs[0]), paclen)
                header, reason = pfh_mod.parse_pfh(entry.data + pfh_mod.END_ITEM)
                self.assertEqual(reason, '')
                self.assertTrue(header.header_sum_ok())
                self.assertEqual(header.file_size - header.body_offset, 300)
                ids = {item_id for item_id, _data in header.items}
                self.assertEqual(ids & {pfh_mod.ID_USER_NAME, pfh_mod.ID_POPT_SHA256}, has)
                # our own receiver lists it among the heard servers with name and body size
                rx = pb_rx.make_receiver({'pb_rx_enabled': True, 'pb_rx_ports': ['0']}, self.clock, SendLog(),
                                         self.data, mycall='MD5XYZ')
                rx.feed(MYCALL, 'QST-1', 0xBD, dirs[0], port='0')
                files = [f for s in rx.rx.snapshot()['servers'] for f in s['files']]
                self.assertEqual([f['size'] for f in files], [300])

    def test_entry_too_large_not_sent(self):
        self.put('a.txt', b'a' * 300)
        srv = self.server(paclen=60, pb_tx_dir=True)
        self.run_for(srv, 300)
        self.assertEqual(self.dir_frames(), [])
        self.assertTrue(self.file_frames())
        self.assertGreater(srv.counters().get('dir_too_big', 0), 0)


class WindowTest(_Base):
    def test_outside_hours_nothing(self):
        self.put('a.txt', b'a' * 300)
        hour = time.localtime(self.clock()).tm_hour
        srv = self.server(pb_tx_hours='%02d-%02d' % ((hour + 2) % 24, (hour + 3) % 24))
        self.run_for(srv, 600)
        self.assertEqual(self.sent.frames, [])

    def test_in_hours_and_parse(self):
        self.assertTrue(pb_tx.in_hours('', 0))
        self.assertFalse(pb_tx.in_hours('x', 0), 'a broken window is fail-closed')
        self.assertFalse(pb_tx.in_hours('25-02', 0))
        now = time.mktime((2026, 12, 24, 23, 30, 0, 0, 0, -1))
        self.assertTrue(pb_tx.in_hours('22-06', now))
        self.assertFalse(pb_tx.in_hours('06-22', now))
        self.assertTrue(pb_tx.in_hours('5-5', now), 'start = end: all day')

    def test_broken_send_window_means_never(self):
        """ R71 (Plan-Wizard M4): a broken pb_tx_hours is kept and read as never, not as '' = always """
        from cfg.ft_cfg import hours_ok, normalize_ft_cfg
        for raw, kept in (('22:00-06:00', '22:00-06:00'), (' 22-6 Uhr ', '22-6 Uhr'), ('25-1', '25-1'),
                          ('22-06', '22-06'), ('', ''), (None, ''), ('x' * 40, 'x' * 16)):
            with self.subTest(raw=raw):
                cfg = normalize_ft_cfg({'pb_tx_hours': raw})
                self.assertEqual(cfg['pb_tx_hours'], kept)
                self.assertEqual(hours_ok(kept), kept in ('22-06', ''))
                if not hours_ok(kept):
                    for hour in range(0, 24, 3):
                        now = time.mktime((2026, 12, 27, hour, 30, 0, 0, 0, -1))
                        self.assertFalse(pb_tx.in_hours(kept, now), (kept, hour))
        self.put('a.txt', b'a' * 100)
        srv = self.server(pb_tx_hours='22:00-06:00')
        self.run_for(srv, 600)
        self.assertEqual(self.file_frames(), [])


class FileIdTest(_Base):
    def ids(self):
        return {f['file_id'] for f in self.file_frames()}

    def test_id_kept_over_restart_and_renewed_on_change(self):
        path = self.put('a.txt', b'one' * 100, mtime=1000)
        srv = self.server()
        self.run_for(srv, 60)
        first = self.ids()
        self.assertEqual(len(first), 1)
        self.sent.frames.clear()
        srv = self.server()                         # a restart: same file, same id
        self.run_for(srv, 60)
        self.assertEqual(self.ids(), first)
        with open(path, 'wb') as fh:
            fh.write(b'two' * 100)
        os.utime(path, (2000, 2000))
        self.sent.frames.clear()
        self.run_for(srv, pb_tx.SCAN_EVERY_S + 60)
        second = self.ids() - first
        self.assertEqual(len(second), 1, 'a changed file gets a new id')
        self.assertNotIn(next(iter(first)), {f['file_id'] for f in self.file_frames()[-5:]})

    def test_removed_id_not_reused(self):
        path = self.put('a.txt', b'a' * 100, mtime=1000)
        srv = self.server()
        self.run_for(srv, 60)
        old = self.ids()
        os.unlink(path)
        self.put('b.txt', b'b' * 100, mtime=2000)
        self.sent.frames.clear()
        self.run_for(srv, pb_tx.SCAN_EVERY_S + 60)
        self.assertTrue(self.ids())
        self.assertFalse(self.ids() & old)

    def test_max_files_oldest_first(self):
        for n in range(5):
            self.put('f%d.txt' % n, bytes([65 + n]) * 100, mtime=1000 + n)
        srv = self.server(pb_tx_max_files=2)
        self.run_for(srv, 300)
        # item 0x02 (8.3 name) right after AA 55 and item 0x01: bytes 12..19 of the first piece
        names = {bytes(f['data'][12:20]) for f in self.file_frames() if f['offset'] == 0}
        self.assertEqual(names, {b'F0      ', b'F1      '})


class RequestTest(_Base):
    def fid(self, srv):
        self.run_for(srv, 30)
        return self.file_frames()[0]['file_id']

    def ask(self, srv, fid, holes, src='MD3ABC', cc=ref.CC_HOLES):
        srv.feed(src, MYCALL, 0xBB, ref.encode_request(fid, 100, holes, cc=cc), port='0')

    def test_flood_reported_once_per_call_and_hour(self):
        self.put('a.txt', b'a' * 3000)
        srv = self.server(pb_tx_req_per_call_h=3)
        fid = self.fid(srv)
        for _ in range(10):
            self.ask(srv, fid, [(0, 10)])
        self.assertEqual(srv.counters()['req_flood'], 7)
        self.assertEqual(srv.reports, [('MD3ABC', '0', 'pacsat_req')])
        self.clock.advance(3601)
        for _ in range(4):
            self.ask(srv, fid, [(0, 10)])
        self.assertEqual(len(srv.reports), 2)

    def test_hole_bytes_once_per_gap(self):
        self.put('a.txt', b'a' * 3000)
        srv = self.server()
        fid = self.fid(srv)
        self.ask(srv, fid, [(1000, 50)])
        self.ask(srv, fid, [(1000, 50)], src='MD4ABC')
        queued = srv.srv.ports['0'].holes
        self.assertEqual(list(queued), [(fid, 1000, 1050)], 'asked twice within the gap: queued once')

    def test_start_request_and_own_call_and_other_dest(self):
        self.put('a.txt', b'a' * 3000)
        srv = self.server()
        fid = self.fid(srv)
        self.ask(srv, fid, (), cc=ref.CC_START)
        self.assertEqual(srv.counters().get('req_start'), 1)
        self.ask(srv, fid, [(0, 10)], src=MYCALL + '-2')
        srv.feed('MD3ABC', 'MD9ABC', 0xBB, ref.encode_request(fid, 100, [(0, 10)]), port='0')
        self.assertNotIn('req_holes', srv.counters(), 'own echo and requests to another call are not ours')

    def test_requests_off_port_ignored(self):
        self.put('a.txt', b'a' * 3000)
        srv = self.server()
        fid = self.fid(srv)
        srv.feed('MD3ABC', MYCALL, 0xBB, ref.encode_request(fid, 100, [(0, 10)]), port='1')
        self.assertNotIn('req_holes', srv.counters())


class SecurityLimitsTest(_Base):
    """ Security-Lesung SECURITY>FILETRANSFER-21: SOLL 1 (calls), SOLL 2 (hole queue), SOLL 3 (out_add source) """

    def fid(self, srv):
        self.run_for(srv, 30)
        return self.file_frames()[0]['file_id']

    def test_fake_calls_do_not_grow_memory(self):
        self.put('a.txt', b'a' * 3000)
        srv = self.server()
        fid = self.fid(srv)
        for n in range(pb_tx.CALLS_MAX + 500):
            srv.feed('MD%dX%s' % (n % 10, chr(65 + n // 260 % 26) + chr(65 + n // 10 % 26)), MYCALL, 0xBB,
                     ref.encode_request(fid, 100, [(0, 1)]), port='0')
        self.assertLessEqual(len(srv.srv.req_times), pb_tx.CALLS_MAX)
        self.clock.advance(pb_tx.HOUR_S + 1)
        self.run_for(srv, pb_tx.SCAN_EVERY_S + 1)
        self.assertEqual(srv.srv.req_times, {}, 'silent calls go after an hour')

    def test_hole_queue_bounded(self):
        self.put('a.txt', b'a' * 60000)
        srv = self.server()
        fid = self.fid(srv)
        srv.srv.ports['0'].next_burst = self.clock() + 10 ** 6       # no burst: the queue only fills
        for n in range(40):
            holes = [(1000 * n + 30 * k, 10) for k in range(32)]
            srv.feed('MD%dABC' % (n % 10) + '-%d' % (n // 10), MYCALL, 0xBB, ref.encode_request(fid, 100, holes),
                     port='0')
        self.assertEqual(len(srv.srv.ports['0'].holes), pb_tx.HOLES_MAX)
        self.assertGreater(srv.counters()['req_holes_dropped'], 0)

    def test_out_add_never_from_the_data_folder(self):
        from cfg.constant import CFG_data_path
        os.makedirs(CFG_data_path, exist_ok=True)
        inside = os.path.join(CFG_data_path, 'popt_pbtx_probe.bin')
        with open(inside, 'wb') as fh:
            fh.write(b'user db')
        self.addCleanup(os.remove, inside)
        outside = os.path.join(self.data, 'probe.bin')                 # a temp folder, not PoPT's data/
        with open(outside, 'wb') as fh:
            fh.write(b'ok')
        sneaky = os.path.join(os.path.dirname(os.path.abspath(CFG_data_path.rstrip('/'))), 'x', '..',
                              CFG_data_path, 'popt_pbtx_probe.bin')
        for path in (inside, os.path.abspath(inside), sneaky):
            with self.assertRaises(ValueError) as cm:
                pb_tx.out_add(path, 4096, root=os.path.join(self.data, 'ft_pacsat'))
            self.assertEqual(str(cm.exception), 'pb_out_data_dir')
        link = os.path.join(self.data, 'link.bin')
        try:
            os.symlink(os.path.abspath(inside), link)
        except (OSError, NotImplementedError):
            link = None
        if link:
            with self.assertRaises(ValueError) as cm:
                pb_tx.out_add(link, 4096, root=os.path.join(self.data, 'ft_pacsat'))
            self.assertEqual(str(cm.exception), 'pb_out_data_dir', 'resolved: a link into data/ as well')
        self.assertTrue(pb_tx.out_add(outside, 4096, root=os.path.join(self.data, 'ft_pacsat')))


class RoundTripTest(_Base):
    """ our server's frames into our receiver: the file arrives byte for byte, also with a PFH over several pieces
        and directory frames in the stream """

    def test_long_pfh_and_dir_frames(self):
        name = 'n' * 200 + '.txt'                   # item 0x26 makes the PFH longer than one piece of 51 bytes
        body = bytes(range(256)) * 12
        self.put(name, body)
        srv = self.server(paclen=64, pb_tx_dir=True, pb_tx_pfh_every=8)
        self.run_for(srv, 3 * 3600)
        rx = make_receiver({'pb_rx_enabled': True, 'pb_rx_ports': ['0']}, self.clock, SendLog(), self.data,
                           mycall='MD5XYZ')
        for dest, pid, info, port, digis in self.sent.frames:
            rx.feed(MYCALL, dest, pid, info, port=port)
        self.assertEqual(rx.state(MYCALL, '0', self.file_frames()[0]['file_id']), 'complete')
        folder = os.path.join(self.data, 'ft_pacsat', 'in', MYCALL)
        got = [n for n in os.listdir(folder) if not n.endswith('.pfh.json')]
        self.assertEqual(len(got), 1)
        with open(os.path.join(folder, got[0]), 'rb') as fh:
            self.assertEqual(fh.read(), body)
        pfh_len = len(pfh_mod.build_pfh(body, user_file_name=name.encode())) - len(body)
        self.assertGreater(pfh_len, 64 - 13)



class WiringTest(unittest.TestCase):
    """ the worker runs the server on every frame and tick; start_service; the flood report; ft_cfg keys """

    def test_worker_feeds_and_ticks_the_server(self):
        from ax25.ax25_ft.pacsat.pb_rx import RxWorker
        calls = []

        class Rx:
            def on_frame(self, *item):
                calls.append(('rx', item[0]))

            def housekeeping(self):
                calls.append(('rx_hk',))

        class Srv:
            def on_frame(self, *item):
                calls.append(('srv', item[0]))

            def housekeeping(self):
                calls.append(('srv_hk',))

        rx, srv = Rx(), Srv()
        worker = RxWorker(rx_fn=lambda: rx, srv_fn=lambda: srv, start=False)
        worker.offer(('0', 'MD2ABC', 'MD1XYZ', 0xBB, 'UI', b'x'))
        worker.process_one(timeout=0.01)
        worker.process_one(timeout=0.01)
        self.assertEqual(calls, [('rx', '0'), ('srv', '0'), ('srv_hk',), ('rx_hk',), ('srv_hk',)])

    def test_server_error_does_not_stop_the_receiver(self):
        from ax25.ax25_ft.pacsat.pb_rx import RxWorker
        seen = []

        class Rx:
            def on_frame(self, *item):
                seen.append(item)

            def housekeeping(self):
                pass

        def broken():
            raise RuntimeError('boom')

        worker = RxWorker(rx_fn=Rx, srv_fn=broken, start=False)
        worker.offer(('0', 'MD2ABC', 'QST-1', 0xBB, 'UI', b'x'))
        self.assertTrue(worker.process_one(timeout=0.01))
        self.assertEqual(len(seen), 1)

    def test_start_service_only_when_switched_on(self):
        from unittest import mock
        from ax25.ax25_ft.pacsat import pb_rx
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={}), \
                mock.patch.object(pb_rx, '_WORKER', None), mock.patch.object(pb_rx, 'rx_worker') as worker:
            self.assertFalse(pb_rx.start_service(object()))
            worker.assert_not_called()
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={'pb_tx_enabled': True}), \
                mock.patch.object(pb_rx, 'rx_worker') as worker, mock.patch.object(pb_rx, '_remember_handler'):
            self.assertTrue(pb_rx.start_service(object()))
            worker.assert_called_once_with()

    def test_security_report_shape(self):
        from unittest import mock
        from ax25.ax25_ft.pacsat import pb_link
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            pb_link.security_report('MD3ABC', '0', 'pacsat_req')
        sec.report.assert_called_once_with('pacsat', '', 'flood', port_id=0, call='MD3ABC', detail='pacsat_req',
                                           call_unproven=True)

    def test_process_server_reports_to_security(self):
        """ R71 (Testwache hint 2): the contract server collects its flood reports in server.reports; the server of
        the process is built with pb_link.security_report as its report hook (get_security().report, see above) """
        from unittest import mock
        from ax25.ax25_ft.pacsat import pb_link, pb_rx
        with mock.patch.object(pb_rx, '_SRV', None), mock.patch.object(pb_rx, '_HANDLER', lambda: None):
            srv = pb_rx.server()
        self.assertIs(srv._report, pb_link.security_report)

    def test_ft_cfg_keys(self):
        from cfg.ft_cfg import getNew_ft_cfg, normalize_ft_cfg
        cfg = getNew_ft_cfg()
        self.assertFalse(cfg['pb_tx_enabled'])
        self.assertEqual((cfg['pb_tx_ports'], cfg['pb_tx_path'], cfg['pb_tx_hours']), ([], '', ''))
        raw = dict(cfg, pb_tx_enabled=1, pb_tx_path='md7abc-1 md8abc', pb_tx_hours=' 22-06 ', pb_tx_airtime_pct=90)
        norm = normalize_ft_cfg(raw)
        self.assertEqual((norm['pb_tx_enabled'], norm['pb_tx_path'], norm['pb_tx_hours'], norm['pb_tx_airtime_pct']),
                         (False, 'MD7ABC-1 MD8ABC', '22-06', 20))
        self.assertEqual(normalize_ft_cfg(dict(cfg, pb_tx_path='A B C D'))['pb_tx_path'], '')
        # R71: a broken window is kept (the server reads it as never), no longer '' = always
        self.assertEqual(normalize_ft_cfg(dict(cfg, pb_tx_hours='9-99'))['pb_tx_hours'], '9-99')
        self.assertFalse(pb_tx.in_hours('9-99', time.time()))
        eff = pb_tx.effective_cfg(normalize_ft_cfg(dict(cfg, pb_tx_max_size_kb=10)))
        self.assertEqual(eff['pb_tx_max_size'], 10 * 1024)


if __name__ == '__main__':
    unittest.main()
