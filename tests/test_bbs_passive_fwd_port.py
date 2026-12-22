"""
Passive forward (PRIO 57) on a real AX25Port: A and B (real L2 stations, SimConn) forward FBB mail on one
channel, PoPT's port D hears both. D's frames go the real way: _process_rx_buf -> _update_monitor ->
PoPTCore.update_monitor -> monitor listener (real PoPTCore methods, no GUI). Condition of the coordinator
(R37): the "no TX" check runs over this real port and monitor path, not over a mock.
Calls are free inventions (MD<n>xxx).
"""
import logging
import random
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT, ax25Digi
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from bbs import bbs_passive_fwd as pf
from classes.CLbuffers import ListBuffer
from core.popt_core import PoPTCore
from portgroup_sim import Clock, Medium, Radio, _make_port, decode
from test_ax25_l2_two_station_sim import SimConn
from mcast_fake import McastEnv, mcast_cfg
from test_bbs_passive_fwd import FakeBBS, SID_A, SID_B, proposals, bin_mail, mail_text, A, B, OWN

TICK = 0.01


def _body(n, seed):
    rnd = random.Random(seed)
    return bytes(rnd.choice(b'abcdefghijklmnopqrstuvwxyz \r') for _ in range(n))


class ListenSim:
    MEMBER_ADD = {A: ('192.0.2.1', 10093), B: ('192.0.2.2', 10094)}

    def __init__(self, loss_d=0.0, loss_ab=0.0, seed=1, baud=9600, paclen=128, maxframe=4, port_typ='KISSTCP',
                 mcast_srv=None):
        """ mcast_srv: a real ax25Multicast; D is then the AXIP port of PoPT's MCast server: A and B do not hear
            each other, every frame reaches the other one only through the server's relay (tx_multicast) """
        self.clock = Clock()
        self.medium = Medium(self.clock, seed=seed)
        self.conn_kw = dict(paclen=paclen, maxframe=maxframe, n2=30, baud=baud)
        core = object.__new__(PoPTCore)
        core._gui_app = None
        core._gui = None
        core._remote_monitor_buffer_tx = SimpleNamespace(buffer_write=lambda conf: None)
        core._cliMon_manager = SimpleNamespace(add_mon_to_buffer=lambda conf: None)
        core._mon_listeners = ()
        core._mon_listeners_lock = threading.Lock()
        core.all_conns = []
        core._routing_engine = None
        core.get_gui = lambda: None
        core.get_all_connections = lambda: {}
        core.connection_manager = SimpleNamespace(new_outgoing_connection=lambda *a, **k: None)
        self.core = core
        self.port = port = _make_port(1, baud)
        del port._update_monitor            # the real AX25Port._update_monitor again
        port._port_cfg['parm_PortTyp'] = 'AXIP' if mcast_srv is not None else port_typ
        self.relayed = []
        if mcast_srv is not None:
            port._port_cfg['parm_axip_Multicast'] = True
            mcast_srv.set_mcast_port(port)
            port._mcast_server = mcast_srv      # as AXIP.init() does on the MCast port

            def tx_multicast(frame):
                self.relayed.append(frame)
                self.medium.radios['D'].send(bytes(frame.data_bytes))
            port.tx_multicast = tx_multicast
        core.port_manager = SimpleNamespace(ax25_ports={1: port}, get_port_by_id={1: port}.get, rx_echo={})
        port._popt_handler = core
        port._reset_ft_wait_timer = lambda frame: None
        port._rx_UI_handler = lambda ax25_frame: None
        port._rx_routing_digi = lambda frame: False
        port.multi_ch_tnc = SimpleNamespace(multi_ch_tx=lambda frame: False, multi_ch_slave_tasks=lambda: None)
        port.pipes = {}
        port._unProto_buf = ListBuffer()
        self.d_tx = []

        def tx_out(frame, ch=0):
            self.d_tx.append(frame)
            self.medium.radios['D'].send(bytes(frame.data_bytes))
        port.tx_out = tx_out
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock, monotonic=self.clock))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT, port_mod, ax25Digi)]
        self._patches += [
            mock.patch.object(port_mod.POPT_CFG, 'get_digi_CFG', lambda: {}),
            mock.patch.object(port_mod.POPT_CFG, 'get_digi_is_enabled', lambda c: False),
            mock.patch.object(port_mod.POPT_CFG, 'get_stationCalls_fm_port', lambda pid: [OWN + '-1']),
            mock.patch.object(port_mod.POPT_CFG, 'get_block_list_by_id', lambda pid: {}),
            mock.patch('cfg.popt_config.POPT_CFG.get_all_stationCalls', return_value=[OWN + '-1']),
            mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFGs_by_typ', return_value=['MD6USR']),
        ]
        for p in self._patches:
            p.start()
        logging.disable(logging.CRITICAL)
        # the MCast server is an AXIP port (UDP): it hears while it relays, frames of A and B do not collide there.
        # As a half-duplex radio it missed a frame now and then while relaying (timing of R41: T1 floor, poll)
        self.medium.add(Radio('D', baud=baud, duplex=mcast_srv is not None),
                        lambda raw: port._process_rx_buf(self._buf(raw, mcast_srv)))
        self.medium.add(Radio('A', baud=baud), self._a_rx)
        self.medium.add(Radio('B', baud=baud), self._b_rx)
        if mcast_srv is None:
            self.medium.link('A', 'B', p=1.0 - loss_ab)
        self.medium.link('A', 'D', p=1.0 - loss_d)
        self.medium.link('B', 'D', p=1.0 - loss_d)
        self.a = SimConn(A, B, incoming=False, **self.conn_kw)
        self.b = None
        self.bbs = FakeBBS()
        self.bbs._port_handler = core      # real add_monitor_listener
        self.passive = pf.PassiveForward(self.bbs)
        self.passive.refresh(force=True)

    def _buf(self, raw, mcast_srv=None):
        buf = RxBuf()
        buf.raw_data = bytes(raw)
        if mcast_srv is not None:
            # AXIP: the UDP sender address of the member
            buf.axip_add = self.MEMBER_ADD.get(decode(raw).from_call.call_str, ('', 0))
        return buf

    def close(self):
        self.passive.close()
        for p in self._patches:
            p.stop()
        logging.disable(logging.NOTSET)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _a_rx(self, raw):
        frame = decode(raw)
        if frame.to_call.call_str == A and not self.a.closed:
            self.a.handle_rx(frame)

    def _b_rx(self, raw):
        frame = decode(raw)
        if frame.to_call.call_str != B:
            return
        if self.b is None:
            if frame.ctl_byte.flag != 'SABM':
                return
            self.b = SimConn(B, A, incoming=True, **self.conn_kw)
            self.b.set_T1()
            self.b.set_T3()
        if not self.b.closed:
            self.b.handle_rx(frame)

    @staticmethod
    def _frames(conn):
        if conn is None or conn.closed:
            return []
        conn.exec_cron()
        if conn.closed or (conn.t2 and conn.t2 > ax25Connection.time.time()):
            return []
        out = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        conn.tx_buf_ctl = []
        conn.tx_buf_2send = []
        conn.REJ_is_set = False
        for frame in out:
            frame.encode_ax25frame()
        return out

    def step(self):
        self.medium.step()
        for frame in self._frames(self.a):
            self.medium.radios['A'].send(bytes(frame.data_bytes))
        for frame in self._frames(self.b):
            self.medium.radios['B'].send(bytes(frame.data_bytes))
        self.port._task_Port()
        if self.clock.now > self.port._TXD:
            self.port._tx_handler()
        self.passive.cron(now=self.clock.now)
        self.clock.now += TICK

    def run_until(self, cond, max_s=900.0):
        end = self.clock.now + max_s
        while not cond():
            if self.clock.now >= end:
                return False
            self.step()
        return True

    def up(self):
        return self.b is not None and self.a.l3_state_id >= 5 and self.b.l3_state_id >= 5

    def say(self, conn_name, data, max_s=900.0):
        """ conn sends data; wait until the other side has it all """
        src, dst = (self.a, self.b) if conn_name == 'A' else (self.b, self.a)
        before = len(dst.rx_data)
        src.tx_raw += data
        return self.run_until(lambda: len(dst.rx_data) >= before + len(data), max_s=max_s)

    def forward(self, mails, fs=None):
        """ FBB session: B's SID, A's SID and proposals, B's FS, A's mails; True if all arrived at B """
        lines = [b'FA B MD5USR WW TEST ' + bid + b' 3000' for bid, _raw in mails]
        ok = self.run_until(self.up, max_s=120)
        ok = ok and self.say('B', SID_B)
        ok = ok and self.say('A', SID_A + proposals(*lines))
        ok = ok and self.say('B', b'FS ' + (fs or b'+' * len(mails)) + b'\r')
        ok = ok and self.say('A', b''.join(raw for _bid, raw in mails))
        ok = ok and self.say('B', b'FF\r')
        self.run_until(lambda: False, max_s=5)      # last acks
        return ok


def _mails(n, seed):
    out = []
    for i in range(n):
        bid = f'{500 + i}_MD2AAA'.encode()
        out.append((bid, bin_mail(mail_text(bid, _body(3000, seed + i)))))
    return out


class TestPassiveRealPort(unittest.TestCase):
    def test_listens_takes_mails_and_never_sends(self):
        with ListenSim() as sim:
            self.assertEqual(sim.core._mon_listeners, (sim.passive.on_frame,))
            mails = _mails(2, 1)
            self.assertTrue(sim.forward(mails))
            self.assertEqual(sorted(m['bid'] for m in sim.bbs.inserted), ['500_MD2AAA', '501_MD2AAA'])
            # never sent: no frame from D's port, nothing on air from D, no connection, no digi job
            self.assertEqual(sim.d_tx, [])
            self.assertEqual(sim.medium.frames('D'), [])
            self.assertEqual(sim.port.connections, {})
            self.assertTrue(sim.port._digi_buf.is_empty)

    def test_switch_off_hears_nothing(self):
        with ListenSim() as sim:
            sim.bbs._pms_cfg['passive_fwd'] = False
            sim.passive.refresh(force=True)
            self.assertEqual(sim.core._mon_listeners, ())
            self.assertTrue(sim.forward(_mails(1, 2)))
            self.assertEqual(sim.bbs.inserted, [])
            self.assertEqual(sim.d_tx, [])

    def test_retransmissions_between_a_and_b(self):
        """ A and B lose frames (REJ, repeats); D hears everything: the mails are taken intact """
        for seed in (3, 4, 5):
            with ListenSim(loss_ab=0.15, seed=seed) as sim:
                mails = _mails(2, seed)
                self.assertTrue(sim.forward(mails), seed)
                texts = {m['bid']: m['raw'] for m in sim.bbs.inserted}
                self.assertEqual(sorted(texts), ['500_MD2AAA', '501_MD2AAA'], seed)
                for bid, _raw in mails:
                    self.assertIn(_body(3000, seed + int(bid[:3]) - 500)[:200], texts[bid.decode()])
                self.assertEqual(sim.d_tx, [])

    def test_lossy_listener_never_stores_broken_mail(self):
        """ D misses frames, A and B do not: a mail is stored intact or not at all """
        stored = dropped = 0
        for seed in range(6, 14):
            with ListenSim(loss_d=0.08, seed=seed) as sim:
                mails = _mails(2, seed)
                self.assertTrue(sim.forward(mails), seed)
                for m in sim.bbs.inserted:
                    i = int(m['bid'][:3]) - 500
                    self.assertIn(_body(3000, seed + i)[-200:].replace(b'\r', b'\n'), m['msg'].replace(b'\r', b'\n'))
                stored += len(sim.bbs.inserted)
                dropped += 2 - len(sim.bbs.inserted)
                self.assertEqual(sim.d_tx, [])
        self.assertGreater(dropped, 0)          # the loss did hit mails


class TestPassiveMcast(McastEnv):
    """ R37 (user): PoPT's own MCast server is a shared medium. Real ax25Multicast on the real port path. """

    def _srv(self):
        srv = self.make_server(mcast_cfg(members=dict(ListenSim.MEMBER_ADD)), port=False)
        self.wake_all()
        return srv

    def test_mcast_server_port_listens_and_only_relays(self):
        with ListenSim(mcast_srv=self._srv()) as sim:
            self.assertTrue(sim.forward(_mails(2, 21)))
            self.assertEqual(sorted(m['bid'] for m in sim.bbs.inserted), ['500_MD2AAA', '501_MD2AAA'])
            self.assertTrue(sim.relayed)                                    # the channel ran over the server
            self.assertEqual({f.from_call.call_str for f in sim.relayed}, {A, B})  # only member frames relayed
            self.assertEqual(sim.d_tx, [])                                  # nothing of our own
            self.assertEqual(sim.port.connections, {})

    def test_plain_axip_port_is_not_heard(self):
        """ Counter-check: the same session on an AXIP port without the MCast flag is dropped """
        with ListenSim(port_typ='AXIP') as sim:
            self.assertTrue(sim.forward(_mails(1, 22)))
            self.assertEqual(sim.bbs.inserted, [])
            self.assertEqual(sim.d_tx, [])

    def test_telnet_port_is_not_heard(self):
        with ListenSim(port_typ='TELNET') as sim:
            self.assertTrue(sim.forward(_mails(1, 23)))
            self.assertEqual(sim.bbs.inserted, [])


if __name__ == '__main__':
    unittest.main()
