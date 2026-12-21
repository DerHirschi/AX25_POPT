"""
DAMA master with real ports and real AX25Conn (TESTWACHE>PLAN-PROTOKOLL-1, R35): one master port and two slave
ports share one simulated channel in memory (INTERN ports, every frame goes to all other ports). The slaves
connect the master, so the master's links are INCOMING: their conn.uid is the reverse of the connections key.
Before the fix the master never released these links (not even the UA) and never counted the answers.
Calls are free inventions (MD<n>xxx).
"""
import threading
import time
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import POPT_CFG

M, A, C = 7, 8, 9
CALLS = {M: 'MD1DMM', A: 'MD2DMA', C: 'MD3DMC'}
WAIT_S = 40


def port_cfg(port_id, **dama):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=port_id, parm_PortName=f'dama {port_id}', parm_PortTyp='INTERN',
               parm_PortParm=('', 0), parm_StationCalls=[CALLS[port_id]],
               parm_intern_peer=A if port_id == M else M, parm_dama_pause_every_s=0)
    cfg.update(dama)
    return cfg


class TestDamaMasterRealPorts(unittest.TestCase):

    def setUp(self):
        stats = dict(POPT_CFG._config.get('stat_cfgs', {}))
        ports = dict(POPT_CFG._config.get('port_cfgs', {}))
        self.addCleanup(lambda: POPT_CFG._config.__setitem__('stat_cfgs', stats))
        self.addCleanup(lambda: POPT_CFG._config.__setitem__('port_cfgs', ports))
        for call in CALLS.values():
            st = getNew_station_cfg()
            st.update(stat_parm_Call=call, stat_parm_Name=call)
            POPT_CFG._config['stat_cfgs'][call] = st
        POPT_CFG._config['port_cfgs'][M] = port_cfg(M, parm_dama_master=True)
        for slave in (A, C):
            POPT_CFG._config['port_cfgs'][slave] = port_cfg(slave, parm_dama_slave_mode='fixed',
                                                            parm_dama_masters=[CALLS[M]])
        self.ports = {}
        self.air = []           # (sender port, decoded frame) of everything sent
        self.air_lock = threading.Lock()
        handler = MagicMock()
        handler.is_running = True
        handler.get_routing_engine = lambda: None
        handler.get_port_by_index = lambda i: self.ports.get(i)
        handler.get_all_ports = lambda: dict(self.ports)
        from UserDB.UserDBmain import UserDB
        handler.userDB = UserDB()
        from ax25.ax25_ports.ax25Port_Intern import InternPort
        test = self

        class Channel(InternPort):
            """ shared channel: what one port sends, all others hear """
            def _tx_device(self, frame, tnc_channel=0):
                heard = AX25Frame()
                heard.decode_ax25frame(bytes(frame.data_bytes))
                with test.air_lock:
                    test.air.append((self.port_id, heard))
                for port_id, port in list(test.ports.items()):
                    if port is not self:
                        port.intern_deliver(frame.data_bytes)

        for port_id in (M, A, C):
            port = Channel(port_id, handler)
            port.set_block_incoming_conn(0)
            self.ports[port_id] = port
            self.addCleanup(port.close_device)
        self.threads = [threading.Thread(target=p.port_tasker, daemon=True) for p in self.ports.values()]
        for th in self.threads:
            th.start()
        self.addCleanup(self._stop)

    def _stop(self):
        for port in self.ports.values():
            port._loop_is_running = False
        for th in self.threads:
            th.join(5)

    def wait(self, cond):
        deadline = time.monotonic() + WAIT_S
        while time.monotonic() < deadline:
            if cond():
                return True
            time.sleep(0.05)
        return cond()

    def master_conn(self, call):
        for conn in list(self.ports[M].connections.values()):
            if conn.to_call_str == call:
                return conn
        return None

    def frames(self, port_id, flag, to_call):
        with self.air_lock:
            return [f for p, f in self.air if p == port_id and f.ctl_byte.flag == flag and f.to_call.call_str == to_call]

    def test_incoming_links_get_ua_and_data_after_poll(self):
        master = self.ports[M]
        links = {}
        for slave in (A, C):
            links[slave] = self.ports[slave].build_new_connection(own_call=CALLS[slave], dest_call=CALLS[M],
                                                                  via_calls=[])
            self.assertTrue(links[slave])
        self.assertTrue(self.wait(lambda: all(c.l3_state_id == 5 for c in links.values())),
                        f'slaves not connected, master events: {list(master._dama_m.events)[-6:]}')
        for slave in (A, C):
            mconn = self.master_conn(CALLS[slave])
            self.assertIsNotNone(mconn)
            self.assertTrue(mconn.is_incoming_conn)
            self.assertNotIn(str(mconn.uid), master.connections)       # the case of the bug: uid != key
            self.assertTrue(self.frames(M, 'UA', CALLS[slave]))
            for frame in self.frames(M, 'UA', CALLS[slave]):
                self.assertFalse(frame.data_bytes[13] & 0x20)           # DAMA bit in the master's frames
        # data both ways: the slaves' I frames after a poll, then the master's I frames with P
        for slave in (A, C):
            links[slave].send_data(b'hello master\r')
        self.assertTrue(self.wait(lambda: all(self.master_conn(CALLS[s]).rx_byte_count >= 13 for s in (A, C))),
                        f'master did not receive, events: {list(master._dama_m.events)[-6:]}')
        for slave in (A, C):
            self.master_conn(CALLS[slave]).send_data(b'hello slave\r')
        self.assertTrue(self.wait(lambda: all(links[s].rx_byte_count >= 12 for s in (A, C))),
                        f'slaves did not receive, events: {list(master._dama_m.events)[-6:]}')
        for slave in (A, C):
            self.assertTrue(self.frames(M, 'I', CALLS[slave]))
            self.assertTrue(self.frames(slave, 'I', CALLS[M]))
            self.assertIn(self.master_conn(CALLS[slave]).l3_state_id, (5, 6, 7, 8, 9))
        # the master counted the slaves' answers: no N2 drop, both users still in the cycle
        users = list(master._dama_m.users)
        self.assertEqual(len(users), 2)
        self.assertTrue(all(master._dama_m.users[u].tries < 2 for u in users))
        # the slaves followed the master
        for slave in (A, C):
            self.assertEqual(self.ports[slave]._dama_master(), CALLS[M])


class TestKeyHelpers(unittest.TestCase):
    """ the connections key is the frames' addr_uid (remote:own); conn.uid of an incoming link is own:remote """

    def test_conn_key_both_directions(self):
        from types import SimpleNamespace
        from ax25.ax25_ports.dama_slave import dama_conn_key
        incoming = SimpleNamespace(uid='MD1DMM:MD2DMA')
        outgoing = SimpleNamespace(uid='MD3DMC:MD1DMM')
        conns = {'MD2DMA:MD1DMM': incoming, 'MD3DMC:MD1DMM': outgoing}
        self.assertEqual(dama_conn_key(conns, incoming), 'MD2DMA:MD1DMM')
        self.assertEqual(dama_conn_key(conns, outgoing), 'MD3DMC:MD1DMM')
        odd = SimpleNamespace(uid='MD4XXX:MD5XXX')
        self.assertEqual(dama_conn_key(dict(conns, **{'MD9KEY:MD1DMM': odd}), odd), 'MD9KEY:MD1DMM')
        self.assertEqual(dama_conn_key({}, odd), 'MD4XXX:MD5XXX')

    def test_frame_key_both_directions(self):
        from types import SimpleNamespace
        from ax25.ax25_ports.dama_slave import dama_frame_key
        conns = {'MD2DMA:MD1DMM': object()}
        self.assertEqual(dama_frame_key(conns, SimpleNamespace(addr_uid='MD2DMA:MD1DMM')), 'MD2DMA:MD1DMM')
        self.assertEqual(dama_frame_key(conns, SimpleNamespace(addr_uid='MD1DMM:MD2DMA')), 'MD2DMA:MD1DMM')
        self.assertEqual(dama_frame_key({}, SimpleNamespace(addr_uid='MD1DMM:MD2DMA')), 'MD2DMA:MD1DMM')


if __name__ == '__main__':
    unittest.main()
