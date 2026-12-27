"""
Testwache R71, blind against doc/protokolle/PACSAT_BROADCAST.md (KOORDINATION: stages 2-4 and the command bit).
Next to test_proto_pacsat_req / _tx (Testwache R64), the rules those do not check:
  [PB-29]  PoPT sends every PACSAT UI frame as an AX.25 command (C bit in the destination SSID byte, clear in the
           source), poll bit clear - through the port's real frame builder;
  3.6.2    full pieces carry exactly PACLEN - 13 data bytes (not only "at most");
  3.6.5    CC = 0 (start) only for files of the out folder, counted; each hole byte at most once per pb_tx_hole_gap_s;
  3.6.9    nothing outside pb_tx_hours (also over midnight), hole requests outside counted req_outside_window;
           at most pb_tx_max_files in the rotation;
  3.6.12   request flood: more than pb_tx_req_per_call_h of one call -> dropped and counted req_flood (the report
           to the security system has no hook in the contract);
  3.6.7    directory frames [PB-28]: none with pb_tx_dir off; with it PID 0xBD to QST-1, flags 0x20 (+0x40 newest),
           CRC right, counted against the burst.
Calls MD<n>xxx, virtual clock.
"""
import os
import time
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
    import test_proto_pacsat_tx as TX
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter
    from tests import test_proto_pacsat_tx as TX

LISTENER = 'MD4LIS'


class CommandBit(unittest.TestCase):
    """ [PB-29] through PortLink.send and the real AX25Port.send_UI_frame """

    def frame_of(self, dest='QST-1', pid=0xBB):
        from ax25.ax25_ft.pacsat import pb_link
        from ax25.ax25_ports.ax25Port import AX25Port
        frames = []
        port = SimpleNamespace(port_id=0, port_typ='KISS', UI_RAW_PID=True,
                               _mh=SimpleNamespace(get_AXIP_fm_DB_MH=lambda call_str='': ('', 0)),
                               _unProto_buf=SimpleNamespace(buffer_write=frames.append))
        port.send_UI_frame = lambda **k: AX25Port.send_UI_frame(port, **k)
        handler = type('H', (), {})()
        handler.port_manager = SimpleNamespace(ax25_ports={0: port})
        link = pb_link.PortLink(handler)
        with mock.patch.object(pb_link.PortLink, 'own_call', staticmethod(lambda port_id: 'MD1XYZ')):
            self.assertTrue(link.send(dest, pid, b'\x10\x01\x00\x00\x00\x80\x00', 0))
        self.assertEqual(len(frames), 1)
        return frames[0].data_bytes

    def test_command_without_poll(self):
        for dest, pid in (('QST-1', 0xBB), ('MD2SRV', 0xBB), ('QST-1', 0xBD)):
            with self.subTest(dest=dest, pid=pid):
                raw = self.frame_of(dest, pid)
                self.assertTrue(raw[6] & 0x80, 'C bit set in the destination SSID byte')
                self.assertFalse(raw[13] & 0x80, 'C bit clear in the source SSID byte')
                self.assertEqual(raw[14], 0x03, 'UI with the poll bit clear')
                self.assertEqual(raw[15], pid)


@adapter.skip_unless('make_server')
class _Srv(unittest.TestCase):
    CFG = TX.TX_ON
    BAUD = {'0': TX.BAUD}
    setUp = TX.ServerTest.setUp
    new_server = TX.ServerTest.new_server
    run_for = TX.ServerTest.run_for
    decoded = TX.ServerTest.decoded

    def file_ids(self):
        return sorted({f['file_id'] for f in self.decoded()})

    def ask(self, fid, cc=2, holes=((0, 50),), src=LISTENER):
        if cc == 2:
            info = ref.encode_request(fid, TX.PACLEN - 13, list(holes))
        else:
            info = bytes([0x10 | cc]) + fid.to_bytes(4, 'little') + (TX.PACLEN - 13).to_bytes(2, 'little')
        self.srv.feed(src, adapter.MYCALL, 0xBB, info, port='0')


class PieceSize(_Srv):
    def test_full_pieces_exactly_paclen_minus_13(self):
        self.run_for(400)
        sizes = [len(f['data']) for f in self.decoded()]
        self.assertTrue(sizes)
        self.assertEqual(max(sizes), TX.PACLEN - 13)
        self.assertGreater(sizes.count(TX.PACLEN - 13), len(sizes) // 2)


class StartAndHoleGap(_Srv):
    def test_start_for_unknown_id_ignored(self):
        self.run_for(30)
        self.ask(0x7FFFFF, cc=0)
        self.assertGreaterEqual(self.srv.counters().get('req_unknown', 0), 1)

    def test_hole_bytes_once_per_gap(self):
        self.run_for(200)
        fid = self.file_ids()[0]
        hole = (15000, 40)
        self.sent.frames.clear()

        def count():
            return sum(1 for f in self.decoded() if f['file_id'] == fid and f['offset'] <= hole[0] < f['offset'] + len(f['data']))
        self.ask(fid, holes=[hole])
        self.run_for(25)
        first = count()
        self.assertGreaterEqual(first, 1, 'hole served')
        for _ in range(5):
            self.ask(fid, holes=[hole], src='MD5L%02d' % _)
            self.run_for(3)
        self.assertEqual(count(), first, 'the same bytes again within pb_tx_hole_gap_s')


class SendWindow(_Srv):
    def at_hour(self, hour):
        lt = time.localtime(self.clock.now)
        self.clock.now = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, 0, 0, 0, 0, -1)) + 86400

    def test_outside_window_silent_and_requests_counted(self):
        self.at_hour(12)
        self.srv = self.new_server(dict(self.CFG, pb_tx_hours='22-06'))
        self.run_for(300)
        self.assertEqual(self.sent.frames, [], 'nothing at 12:00 with window 22-06')
        self.ask(1, holes=[(0, 10)])
        self.run_for(5)
        self.assertGreaterEqual(self.srv.counters().get('req_outside_window', 0), 1)

    def test_inside_window_over_midnight(self):
        for hour in (23, 2):
            with self.subTest(hour=hour):
                self.sent.frames.clear()
                self.at_hour(hour)
                self.srv = self.new_server(dict(self.CFG, pb_tx_hours='22-06'))
                self.run_for(120)
                self.assertTrue(self.sent.frames, f'sends at {hour}:00 with window 22-06')

    def test_broken_window_never_sends(self):
        """ KOORDINATION R71 (18590a704): a broken pb_tx_hours means never, not always (fail-closed) """
        for bad in ('25-30', 'abc', '22-', '7', '22-06-08', '-1-5'):
            with self.subTest(hours=bad):
                self.sent.frames.clear()
                self.srv = self.new_server(dict(self.CFG, pb_tx_hours=bad))
                self.run_for(120)
                self.assertEqual(self.sent.frames, [])

    def test_broken_window_through_the_stored_config(self):
        """ the way of the setup: ft_cfg normalizes pb_tx_hours; a broken window (e.g. '22:00-06:00') must not
        turn into '' (= always) on the way to the server """
        from cfg.ft_cfg import normalize_ft_cfg
        for bad in ('22:00-06:00', '25-30', 'nachts'):
            with self.subTest(hours=bad):
                kept = normalize_ft_cfg({'pb_tx_hours': bad}).get('pb_tx_hours')
                self.assertNotEqual(str(kept or '').strip(), '', 'a broken window became always')
                self.sent.frames.clear()
                self.srv = self.new_server(dict(self.CFG, pb_tx_hours=kept))
                self.run_for(120)
                self.assertEqual(self.sent.frames, [])
        self.assertEqual(normalize_ft_cfg({'pb_tx_hours': '22-06'}).get('pb_tx_hours'), '22-06')

    def test_max_files(self):
        for i in range(4):
            with open(os.path.join(self.out, 'f%d.bin' % i), 'wb') as fh:
                fh.write(bytes([i]) * 300)
        self.srv = self.new_server(dict(self.CFG, pb_tx_max_files=2))
        self.run_for(1500)
        self.assertLessEqual(len(self.file_ids()), 2)


class Flood(_Srv):
    def test_flood_dropped_and_counted(self):
        """ the security report itself is not reachable through the contract make_server (no hook): only the
        counter and that the dropped ones are not served """
        self.run_for(60)
        fid = self.file_ids()[0]
        for i in range(20):
            self.ask(fid, holes=[(100 * i, 10)])
            self.run_for(2)
        c = self.srv.counters()
        self.assertEqual(c.get('req_flood', 0), 20 - 12)
        self.assertEqual(c.get('req_holes', 0), 12)

    def test_flood_reported_once_per_call_and_hour(self):
        """ 3.6.12 (contract server.reports, R71): one report per call and hour, detail pacsat_req """
        self.run_for(60)
        fid = self.file_ids()[0]
        for i in range(30):
            self.ask(fid, holes=[(100 * i, 10)])
            self.run_for(2)
        reps = list(self.srv.reports)
        self.assertEqual(len(reps), 1, reps)
        call, port, detail = reps[0]
        self.assertEqual((str(call).upper(), str(port), detail), (LISTENER, '0', 'pacsat_req'))
        for i in range(15):
            self.ask(fid, holes=[(50 * i, 5)], src='MD6OTH')
            self.run_for(2)
        self.assertEqual(sorted(str(c).upper() for c, _p, _d in self.srv.reports), [LISTENER, 'MD6OTH'],
                         'a second call is reported on its own')
        self.run_for(3700)
        for i in range(15):
            self.ask(fid, holes=[(70 * i, 5)])
            self.run_for(2)
        self.assertEqual([str(c).upper() for c, _p, _d in self.srv.reports].count(LISTENER), 2,
                         'again after the hour')


class DirFrames(_Srv):
    def dir_frames(self):
        return [(d, info) for d, pid, info, _p, _g in self.sent.frames if pid == 0xBD]

    def test_none_when_off(self):
        self.run_for(300)
        self.assertEqual(self.dir_frames(), [])

    def dir_server(self, paclen):
        self.srv = adapter.get('make_server')(dict(self.CFG, pb_tx_dir=True), self.clock, self.sent, self.data_dir,
                                              mycall=adapter.MYCALL, paclen={'0': paclen}, baud=dict(self.BAUD),
                                              maxframe={'0': TX.MAXFRAME})
        self.run_for(300)
        return self.dir_frames()

    def entry_pfh(self, info):
        """ 2.6: flags 1 | file_id 4 | offset 4 | t_old 4 | t_new 4 | PFH without end item | crc 2 """
        self.assertEqual(ref.crc16(info), 0)
        head = info[17:-2]
        return ref.parse_pfh(head + b'\x00\x00\x00'), head

    def test_paclen_128_shorter_pfh(self):
        """ R71 spec 3.6.7: PoPT's PFH (with 0x8050) does not fit PACLEN - 19 = 109 at PACLEN 128: the entry carries
        a shorter valid PFH of the same file - without 0x8050, then without 0x26 - body size unchanged """
        frames = self.dir_server(128)
        self.assertTrue(frames, 'a directory frame at PACLEN 128')
        bb = [ref.decode_broadcast(i)[2] for _d, pid, i, _p, _g in self.sent.frames if pid == 0xBB]
        first = sorted((f for f in bb if f['file_id'] == int.from_bytes(frames[0][1][1:5], 'little')),
                       key=lambda f: f['offset'])
        stream = b''
        for f in first:
            if f['offset'] == len(stream):
                stream += f['data']
        file_pfh = ref.parse_pfh(stream) if stream else None
        for _dest, info in frames:
            self.assertLessEqual(len(info) - 17 - 2, 128 - 19)
            pfh, head = self.entry_pfh(info)
            self.assertIsNotNone(pfh, 'the shorter header is a valid PFH of its own')
            self.assertTrue(pfh['header_sum_ok'], 'header checksum of the shorter header')
            self.assertEqual(pfh['body_offset'], len(head) + 3, 'body offset of the shorter header')
            self.assertNotIn(0x8050, pfh['items'])
            self.assertEqual(pfh['file_size'] - pfh['body_offset'], len(self.body), 'the body size unchanged')
            self.assertEqual(pfh['file_number'], int.from_bytes(info[1:5], 'little'))
        if file_pfh is not None:
            self.assertIn(0x8050, file_pfh['items'], 'the file frames keep the full PFH')

    def test_tiny_paclen_too_big_counted(self):
        frames = self.dir_server(80)
        self.assertEqual(frames, [])
        self.assertGreaterEqual(self.srv.counters().get('dir_too_big', 0), 1)

    def test_on(self):
        self.srv = adapter.get('make_server')(dict(self.CFG, pb_tx_dir=True), self.clock, self.sent, self.data_dir,
                                              mycall=adapter.MYCALL, paclen={'0': 256}, baud=dict(self.BAUD),
                                              maxframe={'0': TX.MAXFRAME})
        self.run_for(300)
        frames = self.dir_frames()
        self.assertTrue(frames)
        for dest, info in frames:
            self.assertEqual(dest.upper(), 'QST-1')
            self.assertIn(info[0] & ~0x40, (0x20,), hex(info[0]))
            self.assertEqual(ref.crc16(info), 0, 'CRC as 2.4 (register 0 over data and CRC)')
        self.assertTrue(any(info[0] & 0x40 for _d, info in frames), 'newest file flagged 0x40')


if __name__ == '__main__':
    unittest.main()
