"""
PRIO 50 (DEV-AX25): port switches parm_T2_learn (F2, learned T2 per link) and parm_rx_wait_bypass
(off/poll/ack: answers before the wait after RX ends), both off by default.

The bypass runs through a real AX25Port with its real port loop (_port_loop, RX via _rx/_process_rx_buf,
_task_Port, _tx_handler, _tx_bypass_rx_wait) on the simulated channel of tests/node_e2e_sim.py: A is connected
to the station of D, D has an I frame, a UI frame, a digi frame and an RX echo frame waiting; A sends an I frame
(starts D's wait after RX, parm_TXD 400 ms) and polls 0.25 s later like TNN after its T1. Checked is what D
sends before its wait ran out (KOORDINATION: the case digi_sim would hide - there the loop is not the real one).
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from node_e2e_sim import NodeSim, STATION
from portgroup_sim import decode

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from ax25.ax25_ports.port_limits import RX_WAIT_BYPASS_MODES
from cfg.default_config import getNew_port_cfg

TXD_S = 0.4


def _ui(to_call, text=b'beacon'):
    frame = AX25Frame(dict(from_call_str=STATION, to_call_str=to_call, via_calls=[]))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.payload = text
    frame.encode_ax25frame()
    return frame


def _kind(frame) -> str:
    ctl = frame.ctl_byte
    if frame.to_call.call_str == 'MD0BCN':
        return 'UI'
    if frame.to_call.call_str == 'MD0DGI':
        return 'DIGI'
    if frame.to_call.call_str == 'MD0ECH':
        return 'ECHO'
    if ctl.flag == 'I':
        return 'I'
    return f"{ctl.flag}{' F' if ctl.pf and not ctl.cmd else ''}{' P' if ctl.pf and ctl.cmd else ''}"


class _RealLoop:
    """ drives D's port 0 through its real _port_loop: sleep() of the port module moves the simulated clock and
        lets A and the channel run; D's device RX goes through _rx/_process_rx_buf """

    def __init__(self, sim: NodeSim):
        self.sim = sim
        self.port = sim.ports[0]
        self.rxq = []
        self.sent = []                     # (time, kind) of everything D puts on the channel
        self.poll_at = None
        self.end = None
        self.rx_txd_end = None              # end of D's wait after RX started by A's I frame
        self.received = []                  # kinds D got from the channel
        self.until = None
        port = self.port
        sim.medium.sinks['D0'] = lambda raw: self.rxq.append(raw)

        def rx():
            if not self.rxq:
                return None
            buf = RxBuf()
            buf.raw_data = self.rxq.pop(0)
            self.received.append((sim.clock.now, _kind(decode(buf.raw_data))))
            return buf

        port._rx = rx
        send = port.tx_out

        def tx_out(frame, ch=0):
            self.sent.append((sim.clock.now, _kind(decode(bytes(frame.data_bytes)))))
            return send(frame, ch)

        port.tx_out = tx_out

    def _sleep(self, seconds):
        sim = self.sim
        sim.medium.step()
        for frame in sim._frames(sim.a):
            sim.medium.radios['A'].send(bytes(frame.data_bytes))
        if self.poll_at is not None and sim.clock.now >= self.poll_at:
            self.poll_at = None
            sim.a.send_RR(pf_bit=True, cmd_bit=True)        # A polls (TNN: its T1 ran out), at once
            poll = sim.a.tx_buf_ctl.pop()
            poll.encode_ax25frame()
            sim.medium.radios['A'].send(bytes(poll.data_bytes))
        sim.clock.now += max(float(seconds), 0.001)
        if sim.clock.now >= self.end or (self.until is not None and self.until()):
            self.port._loop_is_running = False

    def run(self, seconds, until=None):
        self.end = self.sim.clock.now + seconds
        self.until = until
        self.port._loop_is_running = True
        clock = self.sim.clock
        with mock.patch.object(port_mod, 'time', SimpleNamespace(time=clock, monotonic=clock, sleep=self._sleep)):
            self.port._port_loop()


class TestRealPortLoop(unittest.TestCase):
    def _scenario(self, mode, dama=False):
        sim = NodeSim(mode='node', baud=9600)
        self.addCleanup(sim.close)
        for radio in sim.medium.radios.values():
            radio.txd_s, radio.persist = 0.01, 1.0           # fast link (cable, pty): the case of the switch
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(5)                                       # CLI greeting through, everything quiet
        port = sim.ports[0]
        port._port_cfg['parm_rx_wait_bypass'] = mode
        self.assertEqual(port._rx_wait_bypass, mode)
        if dama:
            port._port_cfg['parm_dama_slave_mode'] = 'auto'   # DAMA slave configured (no master heard yet)
            port._dama_init(own_calls=[STATION])
        d_conn = next(iter(port.connections.values()))
        loop = _RealLoop(sim)
        # A's I frame: D's wait after RX starts; 0.25 s later A polls (before the 0.4 s ran out)
        sim.a.tx_raw += b'x\r'
        loop.run(10, until=lambda: any(kind == 'I' for _t, kind in loop.received))
        self.assertTrue(port._TXD > sim.clock.now, 'A\'s I frame started no wait after RX')
        loop.rx_txd_end = port._TXD
        # D: data for A (I frames), a beacon (UI), a digi frame and an RX echo frame wait
        d_conn.send_data(b'D' * 40, gui_echo=False)
        port._unProto_buf.buffer_write(_ui('MD0BCN'))
        port._digi_buf.buffer_write(_ui('MD0DGI'))
        port._digi_TXD = 0.0
        sim.handler.port_manager.rx_echo[0] = SimpleNamespace(tx_buff=[_ui('MD0ECH')])
        loop.poll_at = loop.rx_txd_end - 0.15
        # 5 s: the digi frame waits parm_TXD x 4 after the last RX; A's ack comes after A's T2 (R50 with reserve:
        # about 1 s at 9600 Bd with the factory Kiss values, before 0.6 s)
        loop.run(5.0)
        self.assertIn('RR P', [kind for t, kind in loop.received if t < loop.rx_txd_end])  # poll within the wait
        before = [kind for t, kind in loop.sent if t < loop.rx_txd_end]
        after = [kind for t, kind in loop.sent if t >= loop.rx_txd_end]
        return sim, loop, before, after

    def test_off_nothing_before_the_wait_ends(self):
        _sim, _loop, before, after = self._scenario('off')
        self.assertEqual(before, [])
        for kind in ('I', 'UI', 'DIGI', 'ECHO'):
            self.assertIn(kind, after)

    def test_poll_only_the_answer_with_f(self):
        _sim, _loop, before, after = self._scenario('poll')
        self.assertTrue(before, 'the answer to the poll waited for the end of the wait after RX')
        self.assertEqual(set(before), {'RR F'})
        for kind in ('I', 'UI', 'DIGI', 'ECHO'):
            self.assertIn(kind, after)                       # all of it after the wait, nothing lost

    def test_ack_no_i_ui_digi_echo_before_the_wait_ends(self):
        _sim, _loop, before, after = self._scenario('ack')
        self.assertTrue(before)
        self.assertTrue(set(before) <= {'RR', 'RR F', 'RNR', 'RNR F'}, before)
        for kind in ('I', 'UI', 'DIGI', 'ECHO'):
            self.assertIn(kind, after)

    def test_dama_keeps_the_wait(self):
        _sim, _loop, before, _after = self._scenario('poll', dama=True)
        self.assertEqual(before, [])

    def test_data_reaches_a(self):
        sim, _loop, _before, _after = self._scenario('poll')
        self.assertTrue(sim.run_until(lambda: b'D' * 40 in bytes(sim.a.rx_data), max_s=30))
        self.assertEqual(sim.errors.lines, [])


class _Frame:
    def __init__(self, flag, pf=False, cmd=False):
        self.ctl_byte = SimpleNamespace(flag=flag, pf=pf, cmd=cmd)


class TestBypassFrames(unittest.TestCase):
    """ which frames of tx_buf_ctl may go before the wait ends (AX25Port._bypass_frames) """

    def _pick(self, mode, frames, state=5, t2=0.0):
        conn = SimpleNamespace(l3_state_id=state, t2=t2, tx_buf_ctl=list(frames))
        return port_mod.AX25Port._bypass_frames(None, conn, mode)

    def test_poll(self):
        rr_f, rr, rej_f, rr_p, ua = (_Frame('RR', pf=True), _Frame('RR'), _Frame('REJ', pf=True),
                                      _Frame('RR', pf=True, cmd=True), _Frame('UA', pf=True))
        self.assertEqual(self._pick('poll', [rr_f, rr, rej_f, rr_p, ua]), [rr_f, rej_f])

    def test_ack(self):
        rr_f, rr, rnr, rej = _Frame('RR', pf=True), _Frame('RR'), _Frame('RNR'), _Frame('REJ')
        self.assertEqual(self._pick('ack', [rr_f, rr, rnr, rej]), [rr_f, rr, rnr])

    def test_t2_running_or_link_not_up(self):
        self.assertEqual(self._pick('ack', [_Frame('RR')], t2=ax25Connection.time.time() + 5), [])
        self.assertEqual(self._pick('ack', [_Frame('RR', pf=True)], state=2), [])

    def test_mode_from_port_cfg(self):
        port = SimpleNamespace(_port_cfg={})
        mode = port_mod.AX25Port._rx_wait_bypass.fget
        self.assertEqual(mode(port), 'off')
        for value in RX_WAIT_BYPASS_MODES:
            port._port_cfg['parm_rx_wait_bypass'] = value.upper()
            self.assertEqual(mode(port), value)
        port._port_cfg['parm_rx_wait_bypass'] = 'always'
        self.assertEqual(mode(port), 'off')

    def test_factory_defaults_off(self):
        cfg = getNew_port_cfg()
        self.assertEqual((cfg['parm_T2_learn'], cfg['parm_rx_wait_bypass']), (False, 'off'))


class TestT2Learn(unittest.TestCase):
    """ F2 on a real AX25Conn of D (node_e2e_sim): A repeats its I frame before D's T2 ran out """

    def _repeat(self, learn=True, after_s=0.3, t2_s=1.0):
        sim = NodeSim(mode='node', baud=1200)
        self.addCleanup(sim.close)
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(5)
        port = sim.ports[0]
        d_conn = next(iter(port.connections.values()))
        d_conn._port_cfg.update(parm_T2_learn=learn, parm_T2_auto=False, parm_T2=int(t2_s * 1000))
        d_conn.calc_irtt()
        self.assertEqual(d_conn._parm_T2, t2_s)
        frame = sim.a._get_new_ax25frame()
        frame.ctl_byte.pf = False
        frame.ctl_byte.nr = sim.a.vr
        frame.ctl_byte.ns = sim.a.vs
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'x\r'
        frame.encode_ax25frame()
        raw = bytes(frame.data_bytes)
        records = []
        handler = logging.Handler()
        handler.emit = records.append
        logger = logging.getLogger(ax25Connection.logger.name)
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        old_level = logger.level
        logger.setLevel(logging.INFO)
        self.addCleanup(logger.setLevel, old_level)
        port.rx_handler(decode(raw))
        sim.clock.now += after_s
        port.rx_handler(decode(raw))                         # the repeat (same N(S))
        port.rx_handler(decode(raw))                         # once more: one INFO per link
        infos = [r.getMessage() for r in records if 'parm_T2_learn' in r.getMessage()]
        return d_conn, infos

    def test_repeat_before_t2_halves_it(self):
        conn, infos = self._repeat()
        self.assertAlmostEqual(conn._parm_T2, 0.15, places=3)
        self.assertEqual(len(infos), 1)
        conn.calc_irtt()                                     # a new calculation keeps it
        self.assertAlmostEqual(conn._parm_T2, 0.15, places=3)

    def test_lower_limit(self):
        conn, _infos = self._repeat(after_s=0.004)
        self.assertAlmostEqual(conn._parm_T2, ax25Connection.T2_LEARN_MIN_S, places=4)

    def test_repeat_after_t2_changes_nothing(self):
        conn, infos = self._repeat(after_s=1.5)
        self.assertEqual((conn._parm_T2, infos), (1.0, []))

    def test_switch_off(self):
        conn, infos = self._repeat(learn=False)
        self.assertEqual((conn._parm_T2, infos), (1.0, []))



class TestPortWindow(unittest.TestCase):
    """ port window, expert part 'Acknowledge' (gui/settings/port_settings/protocol_model, R35 pattern) """

    def test_form_and_apply(self):
        from gui.settings.port_settings import protocol_model
        cfg = getNew_port_cfg()
        form = protocol_model.form_of(cfg)
        self.assertEqual((form['t2_learn'], form['rx_wait_bypass']), (False, 'off'))
        self.assertFalse(protocol_model.expert_changed(cfg))
        new, errors = {}, []
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), ({}, []))                # unchanged port saves nothing new
        form.update(t2_learn=True, rx_wait_bypass='ack')
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), (dict(parm_T2_learn=True, parm_rx_wait_bypass='ack'), []))
        self.assertTrue(protocol_model.expert_changed(dict(cfg, **new)))
        self.assertEqual(protocol_model.form_of(dict(cfg, parm_rx_wait_bypass='bogus'))['rx_wait_bypass'], 'off')

    def test_schema(self):
        from cfg import cfg_schema
        for key, typ in (('parm_T2_learn', 'bool'), ('parm_rx_wait_bypass', 'choice')):
            entry = cfg_schema.find('port_cfgs.0.' + key)
            self.assertEqual((entry['type'], entry['restart'], entry['remote']), (typ, True, False), key)
        entry = cfg_schema.find('port_cfgs.0.parm_rx_wait_bypass')
        self.assertEqual(tuple(mode for mode, _names in entry['choices']), RX_WAIT_BYPASS_MODES)

    def test_texts_in_all_languages(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
        keys = ['t2e_grp_ack', 't2e_t2_learn', 't2e_t2_learn_tip', 't2e_rx_wait_bypass', 't2e_rx_wait_bypass_tip']
        keys += [f't2e_rx_wait_bypass_{mode}' for mode in RX_WAIT_BYPASS_MODES]
        for key in keys:
            texts = STR_TABLE_TNC2EMU[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)


if __name__ == '__main__':
    unittest.main()
