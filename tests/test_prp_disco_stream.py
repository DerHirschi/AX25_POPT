"""
Disconnect with a running PRP stream (R41, DEV-Koordination): the remote monitor of the other station
keeps filling the stream queue. The DISC must not wait for it.
- conn_disco ends the subscriptions served on the link (remote monitor, log stream) and drops the
  stream queue at once; user text (raw CLI buffer, PRP prio queue) is still sent;
- the wait for user text has a time limit (ax25Connection.DISCO_FLUSH_S), then DISC anyway;
- a failure while ending the streams never stops the disconnect (B-0318: logged, not silent).
L2 runs in the two-station simulation (real AX25Conn state machine, virtual clock), PRP with a real
PrpTxBuffer and real PRPremote instances (NET/ROM L4 pair).
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3 import ax25Connection
from classes.CLbuffers import ByteArrayBuffer
from prp.prp_const import PRP_OPT_21, PRP_ABORT_FRAME
from prp.prp_tx_buffer import PrpTxBuffer
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, TICK, _data

STREAM_FRAME = b'\x8d\x81\x00' + bytes(60)      # stands for one remote monitor frame (opt 0)


class _Monitor:
    """ The other station has subscribed our monitor: every tick one more stream frame """

    def __init__(self, tx: PrpTxBuffer, with_end=True):
        self.tx = tx
        self.running = True
        self.ended = 0
        if with_end:
            self.end_streams = self._end

    def _end(self):
        self.ended += 1
        self.running = False
        return self.tx.drop_stream()

    def tick(self):
        if self.running:
            self.tx.write_to_buffer((0, STREAM_FRAME))


class PrpSimConn(SimConn):
    """ SimConn with the PRP TX path of AX25Conn: raw CLI buffer + PrpTxBuffer (prio > CLI > stream) """

    def __init__(self, *args, with_end=True, **kw):
        super().__init__(*args, **kw)
        self.ptx = PrpTxBuffer()
        self.raw = ByteArrayBuffer()
        self._prp_remote = _Monitor(self.ptx, with_end)
        self._is_tx_buffer = lambda: self.ptx.is_tx_buffer or not self.raw.is_empty or bool(self._tx_buf_l3)

    def _get_payload_fm_tx_buffer(self):
        return self.ptx.get_payload_fm_tx_buffer(int(self.parm_PacLen), raw_buf=self.raw)

    def _tx_pending_bytes(self):
        return (self.raw.length + self.ptx.pending_bytes +
                sum(len(f.payload) for f in self.tx_buf_unACK.values()))

    def _app_cron(self):
        self._prp_remote.tick()
        return True


def _sim(with_end=True):
    sim = Sim()
    sim.a = PrpSimConn('MD1AAA', 'MD2BBB', incoming=False, with_end=with_end)
    return sim


def _up(sim):
    return sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5)


class TestDiscoWithStream(unittest.TestCase):

    def test_without_fix_stream_holds_disc_until_time_limit(self):
        """ The finding: a stream that keeps coming keeps the send buffer full. Without end_streams the
        DISC only comes through the time limit (before the fix: never) """
        with _sim(with_end=False) as sim:
            self.assertTrue(_up(sim))
            sim.a.conn_disco()
            self.assertTrue(sim.a._await_disco)
            limit = int(ax25Connection.DISCO_FLUSH_S / TICK)
            start = sim.tick
            self.assertFalse(sim.run_until(lambda: sim.a.closed, max_ticks=start + limit - 50))
            self.assertNotIn('DISC+', sim.chan.mon('A'))
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=start + limit + 2000))
            self.assertIn('DISC+', sim.chan.mon('A'))

    def test_running_subscription_ends_user_text_still_sent(self):
        text = _data(400, 3)
        with _sim() as sim:
            self.assertTrue(_up(sim))
            sim.run_until(lambda: False, max_ticks=sim.tick + 30)     # the stream is running
            self.assertTrue(sim.a.ptx.is_tx_buffer or sim.a.tx_buf_unACK)
            sim.a.raw.buffer_write(text)                                # bye text of the CLI
            sim.a.conn_disco()
            self.assertEqual(sim.a._prp_remote.ended, 1)                # subscription ended at once
            self.assertTrue(sim.a._await_disco)                         # text is still to go
            start = sim.tick
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=start + 1500))
            self.assertLess((sim.tick - start) * TICK, 60)
            self.assertIn(text, bytes(sim.b.rx_data))                   # user text complete
            self.assertEqual(sim.chan.mon('A')[-1], 'DISC+')

    def test_long_text_on_slow_link_is_not_cut(self):
        """ AX25>PRP-3: the time counts from the last progress. Text that needs longer than DISCO_FLUSH_S on
        1200 Bd arrives complete, then DISC """
        text = _data(70000, 11)
        with _sim() as sim:
            self.assertTrue(_up(sim))
            sim.a.raw.buffer_write(text)
            sim.a.conn_disco()
            start = sim.tick
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=start + 40000))
            self.assertGreater((sim.tick - start) * TICK, ax25Connection.DISCO_FLUSH_S)   # took longer
            self.assertIn(text, bytes(sim.b.rx_data))
            self.assertEqual(sim.chan.mon('A')[-1], 'DISC+')

    def test_no_progress_cut_after_limit(self):
        """ The other station takes nothing (all I frames lost): DISC after DISCO_FLUSH_S without progress
        (or earlier by N2), never later """
        with _sim() as sim:
            self.assertTrue(_up(sim))
            sim.chan.drop = lambda src, conf, n: src == 'A' and conf.get('ctl_flag') == 'I'
            sim.a.raw.buffer_write(_data(2000, 2))
            sim.a.conn_disco()
            start = sim.tick
            limit = int(ax25Connection.DISCO_FLUSH_S / TICK)
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=start + limit + 2000))

    def test_end_streams_failure_does_not_stop_disconnect(self):
        """ B-0318: a throwing end_streams is logged and the disconnect goes on """
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()
        with _sim() as sim:
            self.assertTrue(_up(sim))

            def boom():
                raise RuntimeError('stub')
            sim.a._prp_remote.end_streams = boom
            sim.a._prp_remote.running = False
            sim.a.ptx.drop_stream()
            logging.disable(logging.NOTSET)
            with self.assertLogs(ax25Connection.logger, level='WARNING') as cm:
                sim.a.conn_disco()
            logging.disable(logging.WARNING)
            self.assertTrue(any('ending PRP streams failed' in line for line in cm.output))
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.b.closed, max_ticks=sim.tick + 1500))


class TestDropStream(unittest.TestCase):

    def test_drop_stream_keeps_prio_and_aborts_open_frame(self):
        tx = PrpTxBuffer()
        tx.write_to_buffer((0, STREAM_FRAME * 3))
        tx.write_to_buffer((0, STREAM_FRAME))
        first = tx.get_payload_fm_tx_buffer(40)                 # stream frame started, rest open
        self.assertTrue(first and tx.has_open_frame)
        tx.write_to_buffer((5, b'\x8d\x81\x05cli-esc'), prio=True)
        dropped = tx.drop_stream()
        self.assertGreater(dropped, len(STREAM_FRAME))
        out = bytes(tx.get_payload_fm_tx_buffer(256))
        self.assertTrue(out.startswith(PRP_ABORT_FRAME))      # receiver drops the started frame
        self.assertIn(b'cli-esc', out)                         # prio (user) data still sent
        self.assertFalse(tx.is_tx_buffer)

    def test_has_user_data_counts_prio_not_stream(self):
        tx = PrpTxBuffer()
        tx.write_to_buffer((0, STREAM_FRAME * 3))
        tx.get_payload_fm_tx_buffer(40)                         # open stream frame
        self.assertFalse(tx.has_user_data)
        tx.write_to_buffer((5, b'\x8d\x81\x05' + bytes(100)), prio=True)
        self.assertTrue(tx.has_user_data)
        tx.drop_stream()
        tx.get_payload_fm_tx_buffer(40)                         # ABORT + start of the prio frame
        self.assertTrue(tx.has_open_frame and tx.has_user_data)  # started prio frame still counts
        tx.get_payload_fm_tx_buffer(256)
        self.assertFalse(tx.has_user_data)

    def test_pending_bytes(self):
        tx = PrpTxBuffer()
        self.assertEqual(tx.pending_bytes, 0)
        tx.write_to_buffer((0, STREAM_FRAME))
        tx.write_to_buffer((5, b'\x8d\x81\x05' + bytes(100)), prio=True)
        self.assertEqual(tx.pending_bytes, len(STREAM_FRAME) + 103)
        tx.get_payload_fm_tx_buffer(40)
        self.assertEqual(tx.pending_bytes, len(STREAM_FRAME) + 63)

    def test_drop_stream_leaves_open_prio_frame(self):
        tx = PrpTxBuffer()
        tx.write_to_buffer((5, b'\x8d\x81\x05' + bytes(100)), prio=True)
        tx.write_to_buffer((0, STREAM_FRAME))
        tx.get_payload_fm_tx_buffer(40)                         # prio frame open
        self.assertEqual(tx.drop_stream(), len(STREAM_FRAME))
        out = bytes(tx.get_payload_fm_tx_buffer(256))
        self.assertNotIn(PRP_ABORT_FRAME, out)
        self.assertEqual(len(out), 100 + 3 - 40)


class TestPrpRemoteEndStreams(unittest.TestCase):
    """ real PRPremote: running remote monitor subscription, then end_streams """

    def _served(self):
        from tests.test_prp_netrom_l4 import _pair
        _eng, a, b = _pair()
        prp = b.prp                                     # b serves its monitor to a
        sm = prp.prp_state_manager
        sm.set_own('gui_rem_mon', True)
        sm.set_own('rem_mon_port', 0)
        sm.set_own('batch_mode', 'off')
        return b, prp

    @staticmethod
    def _frame(n):
        return {'port': 0, 'from_call_str': 'MD3AAA', 'to_call_str': 'MD3BBB', 'uid': 'MD3AAA:MD3BBB',
                'ax25_raw': bytes(40) + bytes([n]), 'tx': False}

    def test_end_streams_ends_subscription_and_queue(self):
        b, prp = self._served()
        self.assertTrue(prp._remote_monitor.is_subscribed())
        for n in range(5):
            prp.remote_monitor_update(self._frame(n))
        self.assertTrue(prp._tx_buffer._tx_buf_prp_Q.length)
        prp.prp_tx(opt_id=PRP_OPT_21, tx_flag=True, data=b'user', prio=True, compress=False)
        prio_before = prp._tx_buffer._tx_buf_prp_prio_Q.length
        self.assertGreater(prp.end_streams(), 0)
        self.assertFalse(prp._remote_monitor.is_subscribed())
        self.assertEqual(prp._tx_buffer._tx_buf_prp_Q.length, 0)
        self.assertEqual(prp._tx_buffer._tx_buf_prp_prio_Q.length, prio_before)
        prp.remote_monitor_update(self._frame(9))                    # monitor keeps running locally
        prp.tasker()
        self.assertEqual(prp._tx_buffer._tx_buf_prp_Q.length, 0)    # nothing new for the stream

    def test_end_streams_never_raises(self):
        _b, prp = self._served()
        with mock.patch.object(prp._tx_buffer, 'drop_stream', side_effect=RuntimeError('stub')):
            with self.assertLogs('', level='WARNING') as cm:
                self.assertEqual(prp.end_streams(), 0)
        self.assertTrue(any('dropping the stream queue failed' in line for line in cm.output))
        self.assertFalse(prp._remote_monitor.is_subscribed())        # closed all the same

    def test_l2_conn_disco_calls_end_streams(self):
        """ AX25Conn.conn_disco (state 5, data left) ends the PRP streams before it waits """
        called = []
        conn = SimpleNamespace(l3_state_id=5, _await_disco=False, uid='MD1AAA:MD2BBB',
                               _prp_remote=SimpleNamespace(end_streams=lambda: called.append(1)),
                               is_tx_buff_empty=False, _del_pipe=lambda: None, _bbsFwd_disc=lambda: None,
                               set_T1=lambda stop=False: None, change_l3_state=lambda s: called.append(('st', s)))
        conn._tx_pending_bytes = lambda: 10
        conn._prp_end_streams = lambda: ax25Connection.AX25Conn._prp_end_streams(conn)
        ax25Connection.AX25Conn.conn_disco(conn)
        self.assertEqual(called, [1])
        self.assertTrue(conn._await_disco)
        self.assertGreater(conn._disco_deadline, 0)


    def test_pending_bytes_unreadable_means_time_from_wish(self):
        """ B-0318: an unreadable byte count is logged and counts as no progress (no endless wait) """
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()
        conn = SimpleNamespace(uid='MD1AAA:MD2BBB', tx_buf_rawData=None, _tx_buf_l3=(), tx_buf_unACK={},
                               _prp_remote=None)
        with self.assertLogs(ax25Connection.logger, level='WARNING') as cm:
            self.assertIsNone(ax25Connection.AX25Conn._tx_pending_bytes(conn))
        self.assertTrue(any('unreadable' in line for line in cm.output))
        changed = []
        conn = SimpleNamespace(uid='x', is_tx_buff_empty=False, _disco_deadline=1.0, _disco_low=5,
                               _await_disco=True, _tx_pending_bytes=lambda: None,
                               change_l3_state=changed.append)
        with mock.patch.object(ax25Connection, 'time', SimpleNamespace(time=lambda: 2.0)):
            with self.assertLogs(ax25Connection.logger, level='WARNING'):
                ax25Connection.AX25Conn._wait_for_disco(conn)
        self.assertEqual(changed, [4])


if __name__ == '__main__':
    unittest.main()
