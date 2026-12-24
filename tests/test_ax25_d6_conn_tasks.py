"""
PRIO 38 D6 (S7, with DEV-NetRom S1): jobs for a link from another thread - the managed digi on another port,
the NET/ROM core or routing worker, the shutdown - are done in the port loop of that link
(AX25Port.request_conn_task; AX25Conn.request_link_disco / request_cli_state / request_rnr / request_conn_disco /
request_unlink). At once when the caller is in that thread already, when no port loop runs or none was started.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ports.ax25Port import AX25Port
from digi_sim import DigiSim


def _port(loop_thread=None, running=True):
    port = object.__new__(AX25Port)
    port.port_id = 1
    port._loop_is_running = running
    port._loop_thread = loop_thread
    port._conn_tasks = deque()
    port._conn_task_keys = set()
    port._conn_task_lock = threading.Lock()
    return port


def _foreign():
    return threading.Thread(target=lambda: None)     # a port loop thread that is not ours


class _Conn(AX25Conn):
    l3_state_id = 0         # a plain attribute instead of the state table


def _conn(port, state=5):
    conn = object.__new__(_Conn)
    conn.own_port = port
    conn.uid = 'MD1AAA:MD3CCC'
    conn.l3_state_id = state
    conn._await_disco = False
    conn.is_RNR = False
    conn.LINK_Connection = None
    for name in ('set_T1', 'change_l3_state', 'conn_disco', 'del_link', 'set_RNR', 'unset_RNR', 'set_busy'):
        setattr(conn, name, mock.Mock(name=name))
    conn.cli = mock.Mock()
    return conn


class TestPortQueue(unittest.TestCase):
    def test_from_another_thread_queued_until_the_port_loop(self):
        port = _port(_foreign())
        job = mock.Mock()
        self.assertTrue(port.request_conn_task('c', job, (1,)))
        job.assert_not_called()
        port._conn_task_drain()
        job.assert_called_once_with(1)

    def test_at_once_in_the_port_thread_without_loop_or_thread(self):
        for port in (_port(threading.current_thread()), _port(_foreign(), running=False), _port(None)):
            job = mock.Mock()
            port.request_conn_task('c', job)
            job.assert_called_once_with()
            self.assertFalse(port._conn_tasks)

    def test_one_pending_job_per_key_and_link(self):
        port = _port(_foreign())
        job = mock.Mock()
        self.assertTrue(port.request_conn_task('c', job, key='k'))
        self.assertFalse(port.request_conn_task('c', job, key='k'))
        self.assertTrue(port.request_conn_task('other', job, key='k'))
        port._conn_task_drain()
        self.assertEqual(job.call_count, 2)
        self.assertTrue(port.request_conn_task('c', job, key='k'))     # free again after the run

    def test_failing_job_does_not_stop_the_queue(self):
        port = _port(_foreign())
        later = mock.Mock()
        port.request_conn_task('c', mock.Mock(side_effect=RuntimeError('x')))
        port.request_conn_task('c', later)
        port._conn_task_drain()
        later.assert_called_once_with()

    def test_task_port_drains(self):
        port = _port(_foreign())
        job = mock.Mock()
        port.request_conn_task('c', job)
        with mock.patch.multiple(AX25Port, _task_connections=mock.DEFAULT, _digi_task=mock.DEFAULT,
                                 _send_beacons=mock.DEFAULT, create=True):
            port._disco_requests = deque()
            port._group_rx_queue = deque()
            port.port_group = None
            try:
                port._task_Port()
            except AttributeError:
                pass        # later parts of the port task need a full port; the jobs come first
        job.assert_called_once_with()

    def test_multi_channel_slave_uses_the_masters_thread(self):
        master = _port(threading.current_thread())
        slave = _port(None)
        slave.multi_ch_tnc = SimpleNamespace(is_multi_ch_slave=True, multi_ch_master_port=master)
        self.assertIs(slave._port_thread(), threading.current_thread())


class TestConnJobs(unittest.TestCase):
    def test_link_disco_while_setting_up_drops_without_disc(self):
        conn = _conn(_port(), state=2)
        conn.request_link_disco('l4 end')
        conn.set_T1.assert_called_once_with(stop=True)
        conn.change_l3_state.assert_called_once_with(0)
        conn.conn_disco.assert_not_called()

    def test_link_disco_up_disc_once(self):
        port = _port(_foreign())
        conn = _conn(port)
        conn.request_link_disco('l4 end', unlink=True)
        conn.request_link_disco('again')                    # pending already: no second (hard) end
        conn.conn_disco.assert_not_called()
        port._conn_task_drain()
        conn.conn_disco.assert_called_once_with()
        conn.del_link.assert_called_once_with()

    def test_link_disco_already_ending_or_gone(self):
        for state, await_disco in ((4, False), (5, True), (0, False)):
            conn = _conn(_port(), state=state)
            conn._await_disco = await_disco
            conn.request_link_disco()
            conn.conn_disco.assert_not_called()

    def test_conn_disco_also_while_setting_up(self):
        conn = _conn(_port(), state=2)
        conn.request_conn_disco('digi end')
        conn.conn_disco.assert_called_once_with()

    def test_cli_state_order(self):
        port = _port(_foreign())
        conn = _conn(port)
        calls = mock.Mock()
        conn.del_link = calls.del_link
        conn.cli = calls.cli
        conn.request_cli_state(1, text='*** back\r', prompt=True, unlink=True)
        calls.assert_not_called()
        port._conn_task_drain()
        self.assertEqual(calls.mock_calls, [mock.call.del_link(), mock.call.cli.change_cli_state(1),
                                            mock.call.cli.send_output('*** back\r'), mock.call.cli.send_prompt()])

    def test_cli_state_dropped_when_the_link_is_gone(self):
        conn = _conn(_port(), state=0)
        conn.request_cli_state(5)
        conn.cli.change_cli_state.assert_not_called()

    def test_rnr_last_wish_wins(self):
        port = _port(_foreign())
        conn = _conn(port)
        conn.request_rnr(True)
        conn.request_rnr(False)
        port._conn_task_drain()
        conn.set_busy.assert_called_once_with('app', False)     # busy reason 'app' (R43 AX25_RNR_HOEFLICHKEIT 3.1)

    def test_stand_in_port_without_queue(self):
        conn = _conn(SimpleNamespace(port_id=1))
        conn.request_rnr(True)
        conn.set_busy.assert_called_once_with('app', True)


class TestLinkDisco(unittest.TestCase):
    def _pair(self, link_state=5, remote=False, digi=False):
        port = _port(_foreign())
        own = _conn(_port())
        link = _conn(port, state=link_state)
        link.send_sys_Msg_to_gui = mock.Mock()
        link.my_call_str = 'MD1AAA'
        link.tx_buf_rawData = mock.Mock()
        del own.del_link
        own.LINK_Connection, own.is_link, own.is_link_remote, own.is_digi = link, True, remote, digi
        own._popt_handler = SimpleNamespace(connection_manager=mock.Mock())
        return own, link, port

    def test_linked_side_ended_in_its_port_loop(self):
        own, link, port = self._pair()
        own.link_disco()
        link.conn_disco.assert_not_called()                 # not from this thread
        port._conn_task_drain()
        link.conn_disco.assert_called_once_with()

    def test_reconnect_back_to_the_cli(self):
        own, link, port = self._pair(remote=True)
        own.link_disco(reconnect=True)
        link.cli.change_cli_state.assert_not_called()
        own_tx = link.tx_buf_rawData.buffer_write
        own_tx.assert_called_once()                         # the text goes into the locked buffer at once
        port._conn_task_drain()
        link.del_link.assert_called_once_with()
        link.cli.change_cli_state.assert_called_once_with(1)
        link.cli.send_prompt.assert_called_once_with()


class TestLinkedL4Session(unittest.TestCase):
    """ The linked side may be a NET/ROM L4 session (no request_* methods): the old direct calls """

    def _own(self, session, remote=False):
        own = _conn(_port())
        del own.del_link
        own.LINK_Connection, own.is_link, own.is_link_remote, own.is_digi = session, True, remote, False
        own._popt_handler = SimpleNamespace(connection_manager=mock.Mock())
        own.tx_buf_rawData = mock.Mock()
        return own

    def test_session_ended_by_conn_disco(self):
        session = mock.Mock(spec=['l3_state_id', 'conn_disco', 'del_link', 'cli', 'uid'], l3_state_id=5)
        self._own(session).link_disco()
        session.conn_disco.assert_called_once_with()

    def test_session_back_to_its_cli(self):
        session = mock.Mock(spec=['l3_state_id', 'conn_disco', 'del_link', 'cli', 'uid'], l3_state_id=5)
        own = self._own(session, remote=True)
        own.link_disco(reconnect=True)
        session.del_link.assert_called_once_with()
        session.cli.change_cli_state.assert_called_once_with(1)
        session.cli.send_prompt.assert_called_once_with()


class TestDigiThreaded(unittest.TestCase):
    """ The managed digi with every port acting as its own thread: RNR, accept and the end of the onward
    link go through the port queues and the digi works as before """

    def test_data_and_disconnect_two_ports(self):
        n = 600
        with DigiSim(ports=(1, 2), digi_ssid=2, threaded=True) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            da, dc = bytes(range(256)) * 2 + bytes(88), bytes(reversed(range(256))) * 2 + bytes(88)
            sim.a.tx_raw += da
            sim.c.tx_raw += dc
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= n and len(sim.a.rx_data) >= n,
                                          max_s=1500))
            self.assertEqual((bytes(sim.c.rx_data), bytes(sim.a.rx_data)), (da, dc))
            sim.a.conn_disco()
            # the jobs run one port round later than before: the digi entry goes with the next round
            self.assertTrue(sim.run_until(lambda: sim.c.closed and sim.a.closed and not sim.d_conns()
                                          and not sim.digi_entries(), max_s=120))
            self.assertEqual(sim.handler.connection_manager.link_connections, {})
            self.assertFalse(any(p._conn_tasks for p in sim.ports.values()))

    def test_disconnect_by_c_two_ports(self):
        with DigiSim(ports=(1, 2), digi_ssid=2, threaded=True) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.c.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.c.closed and sim.a.closed and not sim.d_conns()
                                          and not sim.digi_entries(), max_s=120))

    def test_target_absent_a_gets_dm(self):
        with DigiSim(ports=(1, 2), digi_ssid=2, c_present=False, threaded=True) as sim:
            sim.run_for(600)
            self.assertTrue(any(f.ctl_byte.flag == 'DM' for _s, f in sim.medium.frames('D1')))
            self.assertEqual(sim.d_conns(), [])


if __name__ == '__main__':
    unittest.main()
