"""TW-243 (blind): DAMA slave when the master vanishes during a transfer; PID 0x08 segment error paths.

DAMA. Measure: the DAMA description of the TNN 1.79mh05 manual (DAMA-Ablaufsteuerung: a user station sends only when
the master asks it) and our spec doc/protokolle/foreign_protocols_ax25.md 4.2 (slave: own frames only after the
master's poll; nothing heard from the master for parm_dama_lost_s -> back to CSMA). Said in our own words:
- while the master is active the slave sends nothing unasked, its T1/N2 do not run out in the silence;
- the master comes back before parm_dama_lost_s: the link goes on, the data arrives complete;
- the master stays away: after parm_dama_lost_s the slave is on its own again (CSMA), polls with T1 and gives the
  link up after N2 - it does not hang, and it does not use up N2 while it waited for polls.
Harness: A (real AX25Conn) sends through the DAMA hook of the port (DamaSlavePortMixin._dama_may_send, as
AX25Port._tx_connection_buf does) and every received frame goes to _dama_rx (as AX25Port.rx_handler). The master
MD2BBB is scripted (frames with the DAMA bit, tests/tw243_ax25_helpers.raw_frame).

PID 0x08. Measure: AX.25 2.2 6.6 (segmenter/reassembler) and the layout written in ax25/ax25_l3/ax25Pid8.py (TNN):
first segment 0x80|n + original PID, then n-1 ... 0. A reassembler hands out nothing but a whole, correct L3 frame:
a missing, doubled or stray segment and a new first segment in the middle must not give a wrong frame, and the next
good sequence must come through. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Pid8 import Pid8Reassembler, segment, PID_SEGMENT, MAX_INFO
from ax25.ax25_ports import dama_slave
from ax25.ax25_ports.dama_slave import DamaSlavePortMixin
from tests.test_ax25_l2_two_station_sim import _data
from tests.tw243_ax25_helpers import TapLink, raw_frame

LOST_S = 30.0
POLL_WINDOW = 1.2       # DAMA_POLL_WINDOW_S (1 s) + one sim step of slack


class _Port(DamaSlavePortMixin):
    def __init__(self):
        self.port_id = 0
        self._port_cfg = dict(parm_dama_slave_mode='fixed', parm_dama_masters=['MD2BBB'], parm_dama_lost_s=LOST_S)
        self._dama_init(own_calls=('MD1AAA',))


class DamaLink:
    """ A as DAMA slave against the scripted master MD2BBB """

    def __init__(self, test, n2=5):
        self.link = link = TapLink(axip=False, baud=1200, maxframe=3, n2=n2)
        test.addCleanup(link.close)
        self.a = link.a
        clock = link.sim.clock
        p = mock.patch.object(dama_slave, 'time', SimpleNamespace(time=clock.time, monotonic=clock.time))
        p.start()
        test.addCleanup(p.stop)
        self.port = port = _Port()
        port._dama._clock = clock.time
        port.connections = {'MD2BBB:MD1AAA': link.a}
        link.a.own_port = port      # as a real AX25Port sets it: AX83-6 asks the port whether the DAMA master polls
        self.polls = []             # times the master's polls reach A
        self.master_rx = []         # times of every master frame at A
        sim = link.sim

        def rx_hook(dst, frame, raw):
            port._dama_rx(frame)
            if frame.from_call.call_str == 'MD2BBB':
                self.master_rx.append(sim.tick * 0.1)
                if frame.ctl_byte.cmd and frame.ctl_byte.pf:
                    self.polls.append(sim.tick * 0.1)
            return True
        sim.rx_hook = rx_hook
        orig = sim._port_tx

        def port_tx(src, conn, dst):
            if src == 'A' and clock.now >= conn.t2:
                snd = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
                if snd and not port._dama_may_send(conn, snd):
                    return
            orig(src, conn, dst)
        sim._port_tx = port_tx

    def master(self, kind, **kw):
        self.link.send_raw(raw_frame(kind, dama=True, **kw))

    def connect(self, test):
        link = self.link
        test.assertTrue(link.until(lambda: 'SABM' in link.kinds(), 5))
        self.master('UA', pf=True, cmd=False)
        test.assertTrue(link.until(lambda: self.a.l3_state_id == 5, 5), self.a.l3_state_id)
        for _ in range(3):
            self.poll(0)
        test.assertEqual(self.port._dama_master(), 'MD2BBB')

    def i_sent(self):
        return [c for _t, c in self.link.sent() if c['ctl_flag'] == 'I']

    def received(self):
        """ (V(R), data) of the master as a receiver: A's I frames in order, repeats dropped """
        vr, data = 0, b''
        for c in self.i_sent():
            if c['ctl_ns'] == vr:
                data += bytes(c['payload'])
                vr = (vr + 1) % 8
        return vr, data

    def poll(self, nr, seconds=2.0):
        """ the master polls A; a poll of A in the answer (T1 recovery) gets the master's final """
        m = self.link.mark()
        self.master('RR', nr=nr, pf=True, cmd=True)
        self.link.run(1.0)
        if any(c['ctl_pf'] and c['ctl_cmd'] for _t, c in self.link.sent(m)):
            self.master('RR', nr=self.received()[0], pf=True, cmd=False)
        self.link.run(seconds - 1.0)

    def unasked(self, since, until):
        """ A's frames (not SABM/DISC) in [since, until) that did not follow a master poll within the window """
        out = []
        for t, c in self.link.sent():
            if not since <= t < until or c['ctl_flag'] in ('SABM', 'SABME', 'DISC'):
                continue
            if not any(0 <= t - p <= POLL_WINDOW for p in self.polls):
                out.append((round(t, 1), c['ctl_mon_str']))
        return out


class TestDamaSlaveMasterVanishes(unittest.TestCase):
    def _transfer_then_vanish(self, d, rounds=2):
        d.connect(self)
        t0 = d.link.now()
        d.a.tx_raw += _data(128 * 8, 21)
        for _ in range(rounds):
            d.poll(d.received()[0])
        self.assertTrue(d.i_sent(), 'nothing sent on the polls')
        self.assertEqual(d.unasked(t0, d.link.now()), [], 'frames without a poll while the master is active')
        self.assertTrue(d.a.tx_buf_unACK or d.a.tx_raw, 'transfer already done - the master must vanish in it')
        return d.link.now()

    def test_master_back_before_lost_s(self):
        d = DamaLink(self)
        gone = self._transfer_then_vanish(d)
        n2 = d.a.n2
        d.link.run(LOST_S * 0.7)                         # silence: T1 rests, nothing goes out unasked
        self.assertEqual(d.unasked(gone + POLL_WINDOW, d.link.now()), [])
        self.assertLessEqual(d.a.n2, n2 + 1, 'N2 used up while waiting for a poll')   # strict: test_t1_rests
        self.assertFalse(d.link.ended())
        data = _data(128 * 8, 21)
        for _ in range(30):
            d.poll(d.received()[0])
            if len(d.received()[1]) >= len(data):
                break
        d.poll(d.received()[0])
        self.assertFalse(d.link.ended())
        self.assertEqual(d.received()[1], data)
        self.assertFalse(d.a.tx_buf_unACK)

    def test_t1_rests_while_waiting_for_a_poll(self):
        """ no T1 expiry counts while the slave may not send: N2 is where it was when the master went quiet """
        d = DamaLink(self)
        self._transfer_then_vanish(d)
        n2 = d.a.n2
        d.link.run(LOST_S * 0.7)
        self.assertEqual(d.a.n2, n2, 'a T1 expiry counted while waiting for the poll')

    def test_master_stays_away(self):
        n2_cfg = 5
        d = DamaLink(self, n2=n2_cfg)
        gone = self._transfer_then_vanish(d)
        last = d.master_rx[-1]
        n2 = d.a.n2
        d.link.run(last + LOST_S - 0.5 - d.link.now())
        self.assertEqual(d.unasked(gone + POLL_WINDOW, d.link.now()), [],
                         'sent unasked while the master still counts as active')
        self.assertLessEqual(d.a.n2, n2 + 1, 'N2 used up while waiting for a poll')   # strict: test_t1_rests
        self.assertFalse(d.link.ended())
        m = d.link.mark()
        self.assertTrue(d.link.until(d.link.ended, 900), ('link hangs after the master is lost', d.a.l3_state_id,
                                                          d.link.kinds(m)[-10:]))
        after = [c for _t, c in d.link.sent(m)]
        polls = [c for c in after if c['ctl_pf'] and c['ctl_cmd'] and c['ctl_flag'] in ('RR', 'RNR', 'I')]
        self.assertGreaterEqual(len(polls), 1, [c['ctl_mon_str'] for c in after])
        self.assertLessEqual(len(polls), n2_cfg + 1, [c['ctl_mon_str'] for c in after])


def _frames(pid, payload):
    return [bytes(p) for _pid, p in segment(pid, payload)]


class TestPid8Segments(unittest.TestCase):
    PAYLOAD = _data(1500, 31)
    PID = 0xCC

    def feed(self, rs, parts):
        out = []
        for p in parts:
            got = rs.rx(p)
            if got is not None:
                out.append((int(got[0]), bytes(got[1])))
        return out

    def test_layout(self):
        """ > 256 bytes: PID 0x08, first 0x80|n + PID, then n-1 .. 0, every info field <= 256 """
        segs = segment(self.PID, self.PAYLOAD)
        self.assertTrue(all(pid == PID_SEGMENT for pid, _p in segs))
        self.assertTrue(all(len(p) <= MAX_INFO for _pid, p in segs))
        n = len(segs) - 1
        self.assertEqual(segs[0][1][:2], bytes([0x80 | n, self.PID]))
        self.assertEqual([p[0] for _pid, p in segs[1:]], list(range(n - 1, -1, -1)))
        self.assertEqual(segment(self.PID, self.PAYLOAD[:256]), [(self.PID, self.PAYLOAD[:256])])

    def test_round_trip_once_at_the_end(self):
        rs = Pid8Reassembler()
        parts = _frames(self.PID, self.PAYLOAD)
        out = []
        for i, p in enumerate(parts):
            got = rs.rx(p)
            if i < len(parts) - 1:
                self.assertIsNone(got, i)
            elif got is not None:
                out.append((int(got[0]), bytes(got[1])))
        self.assertEqual(out, [(self.PID, self.PAYLOAD)])

    def test_sizes_around_the_limits(self):
        for n in (257, 511, 512, 765, 766, 4000):
            with self.subTest(n=n):
                data = _data(n, n)
                self.assertEqual(self.feed(Pid8Reassembler(), _frames(0xCF, data)), [(0xCF, data)])

    def test_missing_segment_gives_nothing_then_next_good(self):
        parts = _frames(self.PID, self.PAYLOAD)
        for lost in range(1, len(parts)):
            with self.subTest(lost=lost):
                rs = Pid8Reassembler()
                out = self.feed(rs, parts[:lost] + parts[lost + 1:])
                self.assertEqual(out, [], 'frame with a gap handed out')
                self.assertEqual(self.feed(rs, parts), [(self.PID, self.PAYLOAD)])

    def test_continuation_without_first(self):
        parts = _frames(self.PID, self.PAYLOAD)
        rs = Pid8Reassembler()
        self.assertEqual(self.feed(rs, parts[1:]), [])
        self.assertEqual(self.feed(rs, parts), [(self.PID, self.PAYLOAD)])

    def test_new_first_in_the_middle(self):
        other = _data(900, 32)
        rs = Pid8Reassembler()
        parts = _frames(self.PID, self.PAYLOAD)
        out = self.feed(rs, parts[:3] + _frames(0xCF, other))
        self.assertEqual(out, [(0xCF, other)])

    def test_doubled_segment_never_gives_a_wrong_frame(self):
        parts = _frames(self.PID, self.PAYLOAD)
        for dup in range(len(parts)):
            with self.subTest(dup=dup):
                rs = Pid8Reassembler()
                out = self.feed(rs, parts[:dup + 1] + parts[dup:])
                self.assertIn(out, ([], [(self.PID, self.PAYLOAD)]))
                self.assertEqual(self.feed(rs, parts), [(self.PID, self.PAYLOAD)])

    def test_reordered_segments_never_give_a_wrong_frame(self):
        parts = _frames(self.PID, self.PAYLOAD)
        for i in range(1, len(parts) - 1):
            with self.subTest(swap=i):
                sw = list(parts)
                sw[i], sw[i + 1] = sw[i + 1], sw[i]
                rs = Pid8Reassembler()
                self.assertIn(self.feed(rs, sw), ([], [(self.PID, self.PAYLOAD)]))
                self.assertEqual(self.feed(rs, parts), [(self.PID, self.PAYLOAD)])

    def test_broken_fields(self):
        """ empty field, a first segment without its PID octet, a lone last one: no exception, nothing handed
            out (a lone first segment with n = 0 is a whole frame of one segment) """
        rs = Pid8Reassembler()
        for bad in (b'', b'\x83', b'\x00', b'\x00abc', b'\x05abc', b'\x7f' + b'x' * 255):
            self.assertEqual(self.feed(rs, [bad]), [], bad[:4])
        self.assertEqual(self.feed(rs, _frames(self.PID, self.PAYLOAD)), [(self.PID, self.PAYLOAD)])
        self.assertEqual(self.feed(Pid8Reassembler(), [bytes([0x80, 0xF0]) + b'one']), [(0xF0, b'one')])

    def test_too_big_is_refused_and_bounded(self):
        self.assertEqual(segment(self.PID, bytes(255 * 128)), [])
        rs = Pid8Reassembler()
        parts = [bytes([0x80 | 127, 0xCC]) + b'a' * 254] + [bytes([n]) + b'b' * 255 for n in range(126, -1, -1)]
        out = self.feed(rs, parts + parts[1:])       # the continuation again: out of sequence
        self.assertLessEqual(len(out), 1)
        for _pid, p in out:
            self.assertLessEqual(len(p), rs.max_len)
        self.assertEqual(self.feed(rs, _frames(self.PID, self.PAYLOAD)), [(self.PID, self.PAYLOAD)])


if __name__ == '__main__':
    unittest.main()
