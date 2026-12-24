import cli  # noqa: F401
"""DEV-Telnet T2/T3: virtual AX.25 station, Telnet port with real AX25Conn + node CLI, TCP server."""
import copy
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
from ax25.ax25_ports.telnet.config import normalize_telnet_cfg, getNew_telnet_cfg, validate_telnet_cfg, \
    link_port_allowed
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, FailLock, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetServer
from ax25.ax25_ports.telnet.virtual_l2 import VirtualStation, CONNECTED, CLOSED, WINDOW, DISCONNECTING
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import POPT_CFG
from cli.cli_const import CLI_TELNET_GUEST_CMDS

USER = 'MD2SAW'
NODE = 'MD1NOD'


def popt_frame(flag, cmd=False, pf=False, nr=0, ns=0, payload=b'', to=USER, frm=NODE) -> bytes:
    """ A frame as PoPT (node) sends it to the user. """
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=[]))
    getattr(frame.ctl_byte, f'{flag}cByte')()
    frame.ctl_byte.cmd, frame.ctl_byte.pf, frame.ctl_byte.nr, frame.ctl_byte.ns = cmd, pf, nr, ns
    if flag == 'I':
        frame.pid_byte.text()
        frame.payload = payload
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def decode(raw: bytes):
    frame = AX25Frame()
    frame.decode_ax25frame(raw)
    return frame


class TestVirtualStation(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.client = bytearray()
        self.closed = []
        self.vs = VirtualStation(USER, NODE, to_client=self.client.extend, on_closed=self.closed.append,
                                 clock=lambda: self.now[0])

    def frames(self):
        return [decode(raw) for raw in self.vs.take_rx_frames()]

    def connect(self):
        self.vs.connect()
        sabm = self.frames()
        self.assertEqual([f.ctl_byte.flag for f in sabm], ['SABM'])
        self.assertEqual((sabm[0].from_call.call_str, sabm[0].to_call.call_str), (USER, NODE))
        self.assertEqual(sabm[0].addr_uid, self.vs.uid)
        self.vs.on_tx_frame(popt_frame('UA', pf=True))
        self.assertEqual(self.vs.state, CONNECTED)

    def test_connect_retry_and_timeout(self):
        self.vs.connect()
        self.frames()
        for _ in range(3):
            self.now[0] += 3.1
            self.vs.tick()
            self.assertEqual([f.ctl_byte.flag for f in self.frames()], ['SABM'])
        self.now[0] += 3.1
        self.vs.tick()
        self.assertEqual((self.vs.state, self.closed), (CLOSED, ['timeout']))

    def test_dm_refused(self):
        self.vs.connect()
        self.vs.take_rx_frames()        # the SABM went out (before: a DM answers an older frame)
        self.vs.on_tx_frame(popt_frame('DM', pf=True))
        self.assertEqual(self.closed, [])       # AX25-89: maybe a stray DM of the last session - one more SABM
        self.assertEqual([f.ctl_byte.flag for f in self.frames()], ['SABM'])
        self.vs.on_tx_frame(popt_frame('DM', pf=True))
        self.assertEqual(self.closed, ['refused'])

    def test_data_from_popt_acknowledged(self):
        self.connect()
        self.vs.on_tx_frame(popt_frame('I', cmd=True, ns=0, payload=b'Hello\r'))
        self.vs.on_tx_frame(popt_frame('I', cmd=True, ns=1, payload=b'World\r'))
        self.assertEqual(bytes(self.client), b'Hello\rWorld\r')
        acks = self.frames()
        self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.nr, f.ctl_byte.cmd) for f in acks], [('RR', 2, False)])

    def test_out_of_sequence_rej_once(self):
        self.connect()
        self.vs.on_tx_frame(popt_frame('I', cmd=True, ns=1, payload=b'x'))
        self.vs.on_tx_frame(popt_frame('I', cmd=True, ns=2, payload=b'y'))
        self.assertEqual(bytes(self.client), b'')
        self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.nr) for f in self.frames()], [('REJ', 0)])

    def test_poll_answered_with_final(self):
        self.connect()
        self.vs.on_tx_frame(popt_frame('RR', cmd=True, pf=True, nr=0))
        frames = self.frames()
        self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.pf, f.ctl_byte.cmd) for f in frames], [('RR', True, False)])

    def test_window_and_ack(self):
        self.connect()
        self.vs.send_data(b'a' * (256 * 10))
        frames = self.frames()
        self.assertEqual(len(frames), WINDOW)
        self.assertEqual([f.ctl_byte.ns for f in frames], list(range(7)))
        self.assertTrue(all(len(f.payload) == 256 for f in frames))
        self.vs.on_tx_frame(popt_frame('RR', nr=3))
        frames = self.frames()
        self.assertEqual([f.ctl_byte.ns for f in frames], [7, 0, 1])
        self.assertEqual(self.vs.rx_bytes, 2560)

    def test_rej_go_back_n_and_rnr(self):
        self.connect()
        self.vs.send_data(b'b' * 600)            # 3 frames
        self.frames()
        self.vs.on_tx_frame(popt_frame('REJ', nr=1))
        self.assertEqual([f.ctl_byte.ns for f in self.frames()], [1, 2])
        self.vs.on_tx_frame(popt_frame('RNR', nr=3))
        self.vs.send_data(b'c' * 10)
        self.assertEqual(self.frames(), [])
        self.vs.on_tx_frame(popt_frame('RR', nr=3))
        self.assertEqual([f.ctl_byte.ns for f in self.frames()], [3])

    def test_ack_timeout_polls(self):
        self.connect()
        self.vs.send_data(b'x')
        self.frames()
        self.now[0] += 6
        self.vs.tick()
        frames = self.frames()
        self.assertEqual([(f.ctl_byte.flag, f.ctl_byte.cmd, f.ctl_byte.pf) for f in frames], [('RR', True, True)])
        # final answer without our frame acknowledged -> resend
        self.vs.on_tx_frame(popt_frame('RR', pf=True, nr=0))
        self.assertEqual([f.ctl_byte.ns for f in self.frames()], [0])

    def test_disc_both_sides(self):
        self.connect()
        self.vs.on_tx_frame(popt_frame('DISC', cmd=True, pf=True))
        self.assertEqual([f.ctl_byte.flag for f in self.frames()], ['UA'])
        self.assertEqual(self.closed, ['popt'])
        vs = VirtualStation(USER, NODE, on_closed=self.closed.append, clock=lambda: self.now[0])
        vs.connect()
        vs.take_rx_frames()             # SABM out, then its UA
        vs.on_tx_frame(popt_frame('UA', pf=True))
        vs.disconnect()
        self.assertEqual(vs.state, DISCONNECTING)
        self.assertEqual(decode(vs.take_rx_frames()[-1]).ctl_byte.flag, 'DISC')
        vs.on_tx_frame(popt_frame('UA', pf=True))
        self.assertEqual(self.closed, ['popt', 'client'])

    def test_sabm_while_disconnecting_gets_dm(self):
        """T8: a SABM from PoPT during our DISC must not revive the station."""
        self.connect()
        self.vs.disconnect()
        self.frames()
        self.vs.on_tx_frame(popt_frame('SABM', cmd=True, pf=True))
        self.assertEqual([f.ctl_byte.flag for f in self.frames()], ['DM'])
        self.assertEqual(self.vs.state, DISCONNECTING)

    def test_garbage_never_raises(self):
        self.connect()
        self.vs.on_tx_frame(b'\x00\x01')
        self.vs.on_tx_frame(b'')
        self.assertEqual(self.vs.state, CONNECTED)


class TestTelnetConfig(unittest.TestCase):
    def test_normalize_and_validate(self):
        cfg = normalize_telnet_cfg({'max_sessions': '500', 'login_timeout': 'x', 'station': ' md1nod ',
                                    'link_ports': ['1', 2, 'a', 2]})
        self.assertEqual((cfg['max_sessions'], cfg['login_timeout'], cfg['station']), (100, 60, 'MD1NOD'))
        self.assertEqual(cfg['link_ports'], [1, 2])
        self.assertEqual(normalize_telnet_cfg(None), getNew_telnet_cfg())
        errors = validate_telnet_cfg(dict(getNew_telnet_cfg(), max_per_ip=0, idle_timeout='x'))
        self.assertIn(('max_per_ip', 'tn_err_range'), errors)
        self.assertIn(('idle_timeout', 'tn_err_number'), errors)
        self.assertIn(('station', 'tn_err_station'), errors)
        self.assertTrue(link_port_allowed({'link_ports': 'all'}, 3))
        self.assertFalse(link_port_allowed({'link_ports': [1]}, 3))


class TestTelnetConfigPersistence(unittest.TestCase):
    def test_parm_telnet_survives_port_cfg_update(self):
        """ Main_CFG._update_old_PORT_CFGs() keeps only keys of getNew_port_cfg() (runs at every start). """
        from cfg.popt_config import Main_CFG
        stored = getNew_port_cfg()
        stored.update(parm_PortNr=3, parm_PortTyp='TELNET',
                      parm_telnet=dict(station=NODE, max_sessions=4, link_ports=[1, 2]))
        fake = SimpleNamespace(_config={'port_cfgs': {3: stored}})
        Main_CFG._update_old_PORT_CFGs(fake)
        loaded = fake._config['port_cfgs'][3]['parm_telnet']
        self.assertEqual(normalize_telnet_cfg(loaded)['max_sessions'], 4)
        self.assertEqual(loaded['link_ports'], [1, 2])
        self.assertEqual(getNew_port_cfg()['parm_telnet'], {})
        self.assertIsNot(getNew_port_cfg()['parm_telnet'], getNew_port_cfg()['parm_telnet'])


class TestFailLockAndProbe(unittest.TestCase):
    def test_faillock(self):
        now = [0.0]
        lock = FailLock(3, 60, 600, clock=lambda: now[0])
        self.assertFalse(lock.fail('192.0.2.1'))
        self.assertFalse(lock.fail('192.0.2.1'))
        self.assertTrue(lock.fail('192.0.2.1'))
        self.assertTrue(lock.is_locked('192.0.2.1'))
        now[0] = 601
        self.assertFalse(lock.is_locked('192.0.2.1'))
        lock.fail('192.0.2.2')
        now[0] = 700
        self.assertFalse(lock.fail('192.0.2.2'))       # outside the window
        self.assertFalse(lock.fail('192.0.2.2', lock=False))
        self.assertFalse(lock.fail('192.0.2.2', lock=False))

    def test_probe(self):
        self.assertEqual(fallback_probe(b'GET / HTTP/1.1\r\n'), 'http')
        self.assertEqual(fallback_probe(b'\x16\x03\x01\x00'), 'tls')
        self.assertEqual(fallback_probe(b'\xff\xfb\x18\xff\xfd\x01'), '')
        self.assertEqual(fallback_probe(b'MD2SAW\r\n'), '')
        self.assertEqual(fallback_probe(b'SSH-2.0-OpenSSH_9.6\r\n'), 'ssh')
        self.assertEqual(fallback_probe(b'CONNECT host:443 HTTP/1.1\r\n'), 'http')
        # plain text a user might type is no probe (hint SECURITY>TELNET-1)
        for text in (b'connect MD0XYZ\r\n', b'CONNECT MD0XYZ\r\n', b'Get help\r\n', b'get / http/1.1\r\n'):
            self.assertEqual(fallback_probe(text), '', text)

    def test_external_security_api1(self):
        sec = MagicMock(active=True)
        sec.is_active.return_value = True               # switched on (SECURITY>TELNET-10 MUSS-1)
        sec.accept.return_value = False
        sec.check_data.return_value = False
        sec.allow.return_value = False
        hook = TelnetSecurity(4, getNew_telnet_cfg(), get_security=lambda: sec, probe=fallback_probe)
        self.assertTrue(hook.external)
        self.assertEqual(hook.admit('192.0.2.1'), 'banned')
        sec.accept.assert_called_with('telnet', '192.0.2.1', port_id=4)
        self.assertFalse(hook.rx_allowed('192.0.2.1'))
        self.assertEqual(hook.check_first('192.0.2.1', b'GET / HTTP/1.0\r\n'), 'http')
        sec.check_data.assert_called_with('telnet', '192.0.2.1', b'GET / HTTP/1.0\r\n', expect='text', port_id=4)
        sec.check_data.return_value = True
        self.assertEqual(hook.check_first('192.0.2.1', b'GET / HTTP/1.0\r\n'), '')   # the system decides
        sec.report.assert_not_called()                  # accept/check_data report themselves
        for attempt in range(1, 11):
            self.assertFalse(hook.login_fail('192.0.2.1', USER, 'bad_pw', attempt))  # external bans, not us
        hook.login_ok('192.0.2.1', USER)
        sec.report.assert_any_call('telnet', '192.0.2.1', 'login_ok', port_id=4, call=USER)
        sec.report.assert_any_call('telnet', '192.0.2.1', 'login_fail', port_id=4, call=USER, reason='bad_pw',
                                   attempt=10)

    def test_security_before_api1_and_null(self):
        sec = MagicMock(spec=['active', 'allow', 'allow_tx', 'report', 'count'], active=True)
        sec.allow.return_value = True
        hook = TelnetSecurity(4, getNew_telnet_cfg(), get_security=lambda: sec, probe=fallback_probe)
        self.assertEqual(hook.admit('192.0.2.1'), '')
        sec.report.assert_called_with('telnet', '192.0.2.1', 'tcp_connect', port_id=4)
        self.assertEqual(hook.check_first('192.0.2.1', b'SSH-2.0-x\r\n'), 'ssh')
        sec.report.assert_called_with('telnet', '192.0.2.1', 'protocol_probe', port_id=4, probe='ssh')
        null = TelnetSecurity(4, getNew_telnet_cfg(), get_security=lambda: SimpleNamespace(active=False))
        self.assertFalse(null.external)
        self.assertEqual(null.admit('192.0.2.1'), '')
        self.assertTrue(null.rx_allowed('192.0.2.1'))


# ---------------------------------------------------------------------- port with real AX25Conn
class FakeSession:
    def __init__(self, call):
        self.call, self.ip, self.since, self.queued_lines = call, '192.0.2.5', time.time(), []
        self.out = bytearray()
        self.end_by = None

    def send(self, data):
        self.out += data

    def end(self, by):
        self.end_by = by


class FakeServer:
    def __init__(self, port):
        self.ended = []
        self.stopped = 0

    def start(self):
        pass

    def stop(self):
        self.stopped += 1

    def session_ended(self, session, by, rx, tx):
        self.ended.append((session.call, by, rx, tx))


def _calling_case():
    """ The TestCase whose test (setUp, test method, tearDown or a helper of it) called setup_popt_cfg; None outside
    of a test (soak scripts). """
    frame = sys._getframe(2)
    while frame is not None:
        case = frame.f_locals.get('self')
        if isinstance(case, unittest.TestCase):
            return case
        frame = frame.f_back
    return None


def _cfg_restorer(port_id, call):
    """ Puts the port and the station entry back as they are now (also: removes them if they are missing now). """
    old_port = POPT_CFG.get_port_CFGs().get(port_id)
    old_stat = POPT_CFG.get_stat_CFGs().get(call)
    old_port = copy.deepcopy(old_port) if old_port is not None else None
    old_stat = copy.deepcopy(old_stat) if old_stat is not None else None

    def restore():
        if old_port is None:
            POPT_CFG.del_port_CFG_fm_id(port_id)
        else:
            POPT_CFG.set_port_CFG_fm_id(port_id, old_port)
        if old_stat is None:
            with POPT_CFG._cfg_lock:        # del_stat_CFG_fm_call would also delete user data and save the main CFG
                POPT_CFG._config.get('stat_cfgs', {}).pop(call, None)
        else:
            POPT_CFG.set_stat_CFG_fm_conf(old_stat)
    return restore


def setup_popt_cfg(port_id=7, cli='NODE', telnet=None, case=None):
    """ Station NODE and a TELNET port port_id in the real POPT_CFG. The calling test gets a cleanup that puts both
    back as they were before (case=None: found on the call stack); several calls in one test are undone in reverse
    order, so the state before the first call comes back. Returns the restore function (for callers outside of a
    test, which get no cleanup). """
    restore = _cfg_restorer(port_id, NODE)
    case = case if case is not None else _calling_case()
    if case is not None:
        case.addCleanup(restore)
    stat = getNew_station_cfg()
    stat.update(stat_parm_Call=NODE, stat_parm_cli=cli)
    POPT_CFG.set_stat_CFG_fm_conf(stat)
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=port_id, parm_PortName='TN', parm_PortTyp='TELNET', parm_PortParm=('127.0.0.1', 0),
               parm_StationCalls=[NODE], parm_telnet=dict(telnet or {'station': NODE}))
    POPT_CFG.set_port_CFG_fm_id(port_id, cfg)
    return restore


def make_handler():
    from UserDB.UserDBmain import UserDB
    handler = MagicMock()
    handler.is_running = True
    handler.userDB = UserDB()
    handler.get_routing_engine = lambda: None
    return handler


class TestTelnetPort(unittest.TestCase):
    PORT_ID = 7

    def setUp(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        setup_popt_cfg(self.PORT_ID)
        self.port = TelnetPort(self.PORT_ID, make_handler(), server_factory=FakeServer)
        self.port.set_block_incoming_conn(0)

    def run_port(self, seconds=0.3, min_rounds=5):
        """ Drives the port for this time, but at least min_rounds loop rounds: on a busy machine (full suite) one
        round can take longer than the whole time, and an answer of the node needs several rounds. """
        end = time.time() + seconds
        rounds = 0
        while time.time() < end or rounds < min_rounds:
            rounds += 1
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            for conn in list(self.port.connections.values()):
                conn.rx_tx_buf_guiData.buffer_read_all()     # the GUI drains this in the real program
            time.sleep(0.002)

    def run_port_until(self, cond, timeout=5.0) -> bool:
        """ Drives the port until cond() holds (no fixed time: robust under load in the full run). """
        end = time.time() + timeout
        while not cond() and time.time() < end:
            self.run_port(0.02, min_rounds=1)
        return bool(cond())

    def login(self, call=USER, mode='password'):
        session = FakeSession(call)
        session.mode = mode
        self.assertTrue(self.port.reserve_call(call))
        self.port.submit_session(session)
        self.run_port()
        return session

    def test_fixed_params_and_node(self):
        cfg = POPT_CFG.get_port_CFG_fm_id(self.PORT_ID)
        self.assertEqual((cfg['parm_PacLen'], cfg['parm_MaxFrame'], cfg['parm_TXD']), (256, 7, 0))
        self.assertEqual(self.port.node_station(), NODE)
        self.assertTrue(self.port.device_is_running)
        self.assertTrue(self.port.is_virtual_port)

    def test_node_cli_session(self):
        session = self.login()
        self.assertEqual(list(self.port.connections), [f'{USER}:{NODE}'])
        conn = self.port.connections[f'{USER}:{NODE}']
        self.assertEqual(conn.cli_type, 'NODE')
        self.assertIn(f'{NODE} ('.encode(), bytes(session.out))      # node prompt
        session.out.clear()
        self.port.submit_input(session, b'?\r')
        self.run_port()
        self.assertIn(b'ROUTES', bytes(session.out))                 # node CLI command list
        self.assertEqual(self.port.get_telnet_sessions()[0]['call'], USER)

    def test_own_call_never_opened(self):
        """L4: even if a session with our own call reaches the port, no station with our call is made."""
        session = FakeSession(NODE)
        session.mode = 'call'
        self.assertTrue(self.port.reserve_call(NODE))
        self.port.submit_session(session)
        self.run_port()
        self.assertEqual(session.end_by, 'refused')
        self.assertEqual(self.port.connections, {})
        self.assertEqual(self.port._stations, {})
        self.assertTrue(self.port.reserve_call(NODE))            # released again

    def test_login_mode_on_the_connection(self):
        """ BBS review P19 S2: the mode of this login is kept on the connection (cliBOX reads it for the
        first BBS password); a later change of the UserDB entry does not change it. """
        from ax25.ax25_ports.telnet import telnet_auth
        entry = self.port.popt_handler.userDB.get_entry(USER, add_new=True)
        telnet_auth.set_access(entry, telnet_auth.TN_ACCESS_CALL)
        self.login(mode='call')
        conn = self.port.connections[f'{USER}:{NODE}']
        self.assertEqual(conn.telnet_login_mode, 'call')
        telnet_auth.set_access(entry, telnet_auth.TN_ACCESS_PASSWORD)      # sysop switches during the session
        self.assertEqual(conn.telnet_login_mode, 'call')
        self.login(call='MD9XYZ', mode='guest')
        self.assertEqual(self.port.connections[f'MD9XYZ:{NODE}'].telnet_login_mode, 'guest')

    def test_password_login_mode(self):
        self.login(mode='password')
        self.assertEqual(self.port.connections[f'{USER}:{NODE}'].telnet_login_mode, 'password')

    def test_guest_gets_guest_rights_not_the_calls(self):
        """L3: a guest login claiming a call with level admin gets the telnet guest command list (R-M2: fixed
        level 'telnet_guest', no CONNECT/MONITOR/mailbox), not 'all'; a password login of the same call keeps
        its rights."""
        entry = self.port.popt_handler.userDB.get_entry(USER, add_new=True)
        entry.rights = 'admin'
        session = self.login(mode='guest')
        conn = self.port.connections[f'{USER}:{NODE}']
        self.assertTrue(self.port.is_guest_user(conn))
        self.assertEqual(conn.fixed_rights_level, 'telnet_guest')  # TELNET-16: bound to the connection
        allowed = conn.cli.get_allowed_cmds()
        self.assertTrue(allowed)
        self.assertTrue(set(allowed) <= set(CLI_TELNET_GUEST_CMDS), allowed)
        for cmd in ('CONNECT', 'MONITOR', 'CONV', 'R', 'SP', 'NAME', 'SEC', 'AXIP'):
            self.assertNotIn(cmd, allowed)
        self.assertFalse(conn.cli.is_sysop_auth)
        session.out.clear()
        self.port.submit_input(session, b'ROUTES\r')
        self.run_port()
        self.assertNotIn(b'does not know this command', bytes(session.out))  # display yes, changes need SYS
        self.port.submit_input(session, b'BYE\r')
        self.assertTrue(self.run_port_until(lambda: not self.port.connections))

        self.login(mode='password')
        conn = self.port.connections[f'{USER}:{NODE}']
        self.assertFalse(self.port.is_guest_user(conn))
        self.assertFalse(getattr(conn, 'fixed_rights_level', ''))
        self.assertIn('ROUTES', conn.cli.get_allowed_cmds())
        # N54: the telnet password is no SYS login - admin rights (routing sysop) only after SYS
        self.assertFalse(conn.cli.is_sysop_auth)

    def test_unknown_connection_counts_as_guest(self):
        self.assertTrue(self.port.is_guest_user(SimpleNamespace(to_call_str='MD9XYZ')))

    def test_tnlog_sysop_only(self):
        from unittest.mock import patch, PropertyMock
        from cli.cli_frontends.cliNODE import NodeCLI
        session = self.login()
        # wait for events, never a fixed time: under load in the full run an answer may come after 0.3 s, and a
        # command still queued would then run inside the sysop patch below
        self.assertTrue(self.run_port_until(lambda: bytes(session.out).rstrip().endswith(b'>')), 'no node prompt')
        self.port.popt_handler.port_manager.ax25_ports = {self.PORT_ID: self.port}
        log_dir = tempfile.mkdtemp(prefix='popt_tn_cli_')
        self.addCleanup(shutil.rmtree, log_dir, True)
        self.port.server.access_log = TelnetAccessLog(log_dir)
        self.port.server.access_log.log('login_fail', self.PORT_ID, '192.0.2.9', 'MD9XYZ', reason='bad_pw')
        self.addCleanup(self.port.server.access_log.stop)

        def command(line: bytes) -> bytes:
            session.out.clear()
            self.port.submit_input(session, line)
            self.assertTrue(self.run_port_until(lambda: bytes(session.out).rstrip().endswith(b'>'), timeout=30),
                            f'no answer to {line!r}')
            return bytes(session.out)
        self.assertNotIn(b'192.0.2.5', command(b'TNLOG S\r'))             # normal user: unknown command
        with patch.object(NodeCLI, 'is_sysop_login', new_callable=PropertyMock, return_value=True):
            self.assertIn(b'192.0.2.5', command(b'TNLOG S\r'))
            self.assertIn(b'MD9XYZ', command(b'TNLOG F md9xyz\r'))

    def test_client_leaves(self):
        session = self.login()
        self.port.submit_client_closed(session)
        self.run_port()
        self.assertEqual(session.end_by, 'client')
        self.assertEqual(self.port.server.ended[0][:2], (USER, 'client'))
        self.assertEqual(self.port.session_count(), 0)
        self.assertTrue(self.port.reserve_call(USER))               # call free again

    def test_popt_disconnects(self):
        session = self.login()
        session.out.clear()
        self.port.submit_input(session, b'BYE\r')
        self.run_port(0.6)
        self.assertEqual(session.end_by, 'popt')
        self.assertEqual(self.port.session_count(), 0)
        self.assertEqual(self.port.server.ended[0][:2], (USER, 'popt'))

    def test_relogin_after_bye(self):
        """T1: the UA for PoPT's DISC must reach PoPT, else the connection hangs and a re-login is refused."""
        prompt = f'{NODE} ('.encode()
        session = self.login()
        self.assertTrue(self.run_port_until(lambda: prompt in bytes(session.out)))
        self.port.submit_input(session, b'BYE\r')
        self.assertTrue(self.run_port_until(lambda: session.end_by is not None and not self.port.connections))
        self.assertEqual(session.end_by, 'popt')
        self.assertEqual(dict(self.port.connections), {})            # PoPT got the UA: link gone
        again = self.login()
        self.assertTrue(self.run_port_until(lambda: prompt in bytes(again.out) or again.end_by is not None))
        self.assertIsNone(again.end_by)
        self.assertIn(prompt, bytes(again.out))                       # node prompt again

    def test_shutdown_in_port_thread_with_logout(self):
        """T15: close_device from a foreign thread does not touch the stations; T13: the port thread ends
        every session with a logout entry (by 'shutdown') and stops the access log."""
        session = self.login()
        stats = self.port.server
        stats.access_log = MagicMock()
        worker = threading.Thread(target=self.port.close_device)
        worker.start()
        worker.join(2)
        self.assertEqual(self.port.session_count(), 1)            # untouched by the foreign thread
        self.assertEqual(stats.stopped, 1)
        self.port.close_device()                                  # port thread (it ran the loop in run_port)
        self.assertEqual(self.port.session_count(), 0)
        self.assertEqual(stats.ended[0][:2], (USER, 'shutdown'))
        self.assertEqual(session.end_by, 'shutdown')
        self.assertEqual(stats.stopped, 1)                        # server stopped only once
        stats.access_log.stop.assert_called_once()
        self.assertTrue(self.port.reserve_call(USER))

    def test_large_output_window(self):
        session = self.login()
        conn = self.port.connections[f'{USER}:{NODE}']
        conn.send_data(b'Z' * 5000 + b'\r')
        self.run_port(1.0)
        self.assertEqual(bytes(session.out).count(b'Z'), 5000)

    def test_no_tx_on_air_and_no_outgoing(self):
        frame = AX25Frame(dict(from_call_str=NODE, to_call_str='CQ', via_calls=[]))
        frame.ctl_byte.UIcByte()
        frame.pid_byte.text()
        frame.payload = b'beacon'
        frame.encode_ax25frame()
        self.port._tx_device(frame)                     # no station 'CQ': dropped, no exception
        self.assertFalse(self.port.build_new_connection(NODE, 'MD1ABC', []))

    def test_link_port_gate(self):
        self.port.telnet_cfg['link_ports'] = [1, 2]
        self.assertTrue(self.port.link_port_allowed(1))
        self.assertFalse(self.port.link_port_allowed(3))
        self.assertFalse(self.port.link_port_allowed(self.PORT_ID))

    def test_guest_and_call_mode_no_radio_ports_by_default(self):
        """T6 (user decision): guests and access mode 'call' get no radio ports unless guest_link_ports allows."""
        from ax25.ax25_ports.telnet.config import user_may_send
        self.assertEqual(self.port.telnet_cfg['guest_link_ports'], [])
        user = self.login()
        guest = self.login('MD9XYZ', mode='guest')
        caller = self.login('MD1CAL', mode='call')
        conns = {c.to_call_str: c for c in self.port.connections.values()}
        self.assertTrue(self.port.link_port_allowed(1, conns[USER]))
        self.assertFalse(self.port.link_port_allowed(1, conns['MD9XYZ']))
        self.assertFalse(self.port.link_port_allowed(1, conns['MD1CAL']))
        self.assertFalse(self.port.link_port_allowed(1))                     # caller without conn: strict
        self.assertFalse(user_may_send(conns['MD9XYZ'], 1))
        self.port.telnet_cfg.update(guest_link_ports=[1, 2], link_ports=[1])
        self.assertTrue(self.port.link_port_allowed(1, conns['MD9XYZ']))
        self.assertFalse(self.port.link_port_allowed(2, conns['MD9XYZ']))      # link_ports still applies
        self.assertTrue(user_may_send(SimpleNamespace(own_port=SimpleNamespace()), 5))   # radio port: no gate
        # connect from the node CLI: the connection manager passes the user's conn to the gate
        from core.connection_manager import ConnectionManager
        self.port.telnet_cfg.update(guest_link_ports=[], link_ports='all')
        radio = SimpleNamespace(dualPort_primaryPort=None, port_typ='KISSTCP',
                                build_new_connection=lambda **kw: False)
        mgr = SimpleNamespace(_popt_handler=SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={1: radio})),
                              _mh=lambda: SimpleNamespace(mh_get_data_fm_call=lambda c, p: None,
                                                          get_AXIP_fm_DB_MH=lambda c: ('', 0)))
        ok, msg = ConnectionManager.new_outgoing_connection(mgr, 'MD0ABC', 'MD1CAL', port_id=1, axip_add=('', 0),
                                                            link_conn=conns['MD1CAL'])
        self.assertEqual((ok, msg), (False, 'Error: Port 1 not allowed'))
        ok, msg = ConnectionManager.new_outgoing_connection(mgr, 'MD0ABC', 'MD9XYZ', port_id=1, axip_add=('', 0),
                                                            link_conn=conns['MD9XYZ'])
        self.assertEqual((ok, msg), (False, 'Error: Not allowed'))       # guest: never (CLI-55 A, TELNET-20)
        ok, msg = ConnectionManager.new_outgoing_connection(mgr, 'MD0ABC', USER, port_id=1, axip_add=('', 0),
                                                            link_conn=conns[USER])
        self.assertNotEqual(msg, 'Error: Port 1 not allowed')
        for session in (guest, caller, user):
            self.assertIsNone(session.end_by)

    def test_achat_respects_port_rules(self):
        """T2: ACHAT <call> <port> sends APRS with the user's call: only on allowed ports."""
        # N54: the default level is 'guest' (no ACHAT); the sysop gave both stations 'basic'
        for call in ('MD9XYZ', USER):
            self.port._popt_handler.userDB.get_entry(call, add_new=True).rights = 'basic'
        guest = self.login('MD9XYZ', mode='call')     # access 'call': guest ports
        guest.out.clear()
        self.port.submit_input(guest, b'ACHAT ALL 1\r')
        self.run_port()
        self.assertIn(b'Port 1 not allowed', bytes(guest.out))
        user = self.login()
        self.port.telnet_cfg['link_ports'] = [2]
        user.out.clear()
        self.port.submit_input(user, b'ACHAT ALL 1\r')
        self.run_port()
        self.assertIn(b'Port 1 not allowed', bytes(user.out))

    def test_no_routing_links_on_telnet_port(self):
        from core.routing.admin import RoutingAdmin, AdminError
        radio = SimpleNamespace(is_virtual_port=False)
        engine = SimpleNamespace(popt=SimpleNamespace(port_manager=SimpleNamespace(
            ax25_ports={1: radio, self.PORT_ID: self.port})))
        admin = RoutingAdmin(engine)
        self.assertTrue(admin._port_exists(1))
        self.assertFalse(admin._port_exists(self.PORT_ID))
        self.assertFalse(admin._port_exists(5))
        with self.assertRaises(AdminError):
            admin.link_add('N', self.PORT_ID, 'TNET', 'MD0ABC', [])

    def test_l4_connect_only_on_allowed_ports(self):
        import threading as th
        from core.routing.engine import RoutingEngine
        node = SimpleNamespace(call='MD0ABC', alias='ABC')
        peer = SimpleNamespace(port_id=2, call='MD0NBR')
        def find_best(call, typ, notthis=None, port_ok=None):
            # only route over port 2; with a port filter (DEV-NetRom, per circuit) that may hide it
            if port_ok is not None and not port_ok(peer.port_id):
                return 0, None
            return 200, peer

        db = SimpleNamespace(lock=th.RLock(), find_node=lambda d: node, find_alias=lambda d: None,
                             find_best=find_best)
        engine = SimpleNamespace(enabled=True, node_call=NODE, db=db, is_own_call=lambda c: False)
        self.login()                                    # a known password session, no guest (CLI-55 A)
        conn = SimpleNamespace(own_port=self.port, to_call_str=USER)
        self.port.telnet_cfg['link_ports'] = [1]
        session, err = RoutingEngine.cli_l4_connect(engine, conn, 'ABC')
        self.assertIsNone(session)
        # before the DEV-NetRom port filter: setup gate; after it: no route over an allowed port
        self.assertIn(err, ('Port 2 not allowed', 'No route to MD0ABC over an allowed port'))

    def test_netrom_port_filter_with_real_telnet_port(self):
        """ DEV-NetRom per-circuit filter (routing_db.user_port_filter / find_best(port_ok)) with the
        real TelnetPort as uplink port. Skipped until feature/netrom-autolink-portfilter is merged. """
        try:
            from core.routing.routing_db import user_port_filter, RoutingDB
        except ImportError:
            self.skipTest('DEV-NetRom port filter not on this branch')
        self.login()                # the filter decides per user: an unknown connection is limited
        conn = SimpleNamespace(own_port=self.port, to_call_str=USER)
        self.port.telnet_cfg['link_ports'] = [1]
        port_ok = user_port_filter(conn)
        self.assertTrue(port_ok(1))
        self.assertFalse(port_ok(2))
        self.assertFalse(port_ok(self.PORT_ID))
        self.port.telnet_cfg['link_ports'] = 'all'         # filter follows the port config
        self.assertTrue(port_ok(2))
        self.assertFalse(port_ok(self.PORT_ID))
        self.assertIn('port_ok', RoutingDB.find_best.__code__.co_varnames)

    def test_netrom_port_filter_per_user_with_guest_online(self):
        """ T6 in the routing filter: a guest online must not restrict a full user (DEV-NetRom). """
        from core.routing.routing_db import user_port_filter
        self.login()
        self.login('MD3GST', mode='guest')
        self.port.telnet_cfg.update(link_ports='all', guest_link_ports=[])
        full = user_port_filter(SimpleNamespace(own_port=self.port, to_call_str=USER))
        guest = user_port_filter(SimpleNamespace(own_port=self.port, to_call_str='MD3GST'))
        self.assertTrue(full(1))
        self.assertFalse(guest(1))
        self.assertFalse(full(self.PORT_ID))

    def test_duplicate_call_reserved(self):
        self.login()
        self.assertFalse(self.port.reserve_call(USER))

    def test_station_without_node_cli(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        setup_popt_cfg(8, cli='USER')
        port = TelnetPort(8, make_handler(), server_factory=FakeServer)
        self.assertFalse(port.device_is_running)
        self.assertEqual(port.node_station(), '')


# ---------------------------------------------------------------------- TCP server
class FakePort:
    def __init__(self, **cfg):
        self.port_id = 9
        self.telnet_cfg = normalize_telnet_cfg(dict(dict(station=NODE, fail_lock_count=3), **cfg))
        self.sessions, self.inputs, self.closed = [], [], []
        self._reserved = set()
        self.node = NODE

    def port_get_port_cfg(self):
        return {'parm_PortParm': ('127.0.0.1', 0)}

    def node_station(self):
        return self.node

    def reserve_call(self, call):
        if call in self._reserved:
            return False
        self._reserved.add(call)
        return True

    def release_call(self, call):
        self._reserved.discard(call)

    def is_reserved(self, call):
        return call in self._reserved

    def submit_session(self, session):
        self.sessions.append(session)
        session.send(b'Welcome to the node\rMD1NOD> ')

    def submit_input(self, session, data):
        self.inputs.append(data)
        if data.strip() == b'BYE':
            session.send(b'73\r')
            session.end('popt')

    def submit_client_closed(self, session):
        self.closed.append(session.call)


class FakeUserDB:
    def __init__(self):
        self.db = {
            'MD2SAW': SimpleNamespace(telnet_access='password', blocked=False,
                                      telnet_pw_hash=telnet_auth.hash_password('geheim1', iterations=1000)),
            'MD1CAL': SimpleNamespace(telnet_access='call', blocked=False, telnet_pw_hash=None),
            'MD2BLK': SimpleNamespace(telnet_access='call', blocked=True, telnet_pw_hash=None),
            'MD3OFF': SimpleNamespace(telnet_access='off', blocked=False, telnet_pw_hash=None),
        }

    def get_entry(self, call, add_new=True):
        assert not add_new, 'telnet must never create user DB entries'
        return self.db.get(call)


class Client:
    def __init__(self, addr):
        self.sock = socket.create_connection(addr, timeout=2)
        self.buf = b''

    def send(self, data):
        self.sock.sendall(data)

    def read_until(self, token: bytes, timeout=3.0):
        end = time.time() + timeout
        while token not in self.buf and time.time() < end:
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            self.buf += chunk
        found = token in self.buf
        data, self.buf = (self.buf.split(token, 1)[0] + token, self.buf.split(token, 1)[1]) if found else (self.buf, b'')
        return data if found else None

    def closed(self, timeout=3.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            self.sock.settimeout(0.2)
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return True
            if not chunk:
                return True
            self.buf += chunk
        return False

    def close(self):
        self.sock.close()


class TestTelnetServer(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_tn_srv_')
        self.log = TelnetAccessLog(self.dir)
        self.clients = []

    def start(self, **cfg):
        self.port = FakePort(**cfg)
        self.server = TelnetServer(self.port, user_db=FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: None,
                                                           probe=fallback_probe))
        self.server.start()
        return self.server.local_addr

    def client(self):
        client = Client(self.server.local_addr)
        self.clients.append(client)
        return client

    def tearDown(self):
        for client in self.clients:
            client.close()
        if hasattr(self, 'server'):
            self.server.stop()
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def kinds(self):
        return [entry['k'] + ':' + str((entry.get('d') or {}).get('reason', (entry.get('d') or {}).get('mode', '')))
                for entry in self.log.recent(0)]

    def wait(self, cond, timeout=3.0):
        end = time.time() + timeout
        while not cond() and time.time() < end:
            time.sleep(0.02)
        return cond()

    def test_password_login_and_bye(self):
        self.start(banner='PoPT Telnet')
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(b'md2saw-3\r\n')
        self.assertIsNotNone(c.read_until(b'Password: '))
        c.send(b'geheim1\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertEqual(self.port.sessions[0].call, 'MD2SAW-3')
        c.send(b'MH\r\nBYE\r\n')
        self.assertIsNotNone(c.read_until(b'73\r\n'))
        self.assertTrue(c.closed())
        self.assertEqual(self.port.inputs, [b'MH\r', b'BYE\r'])
        self.assertIn('login_ok:password', self.kinds())

    def test_call_only_with_nc_style_client(self):
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\n')                       # bare LF like nc/scripts
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertIn('login_ok:call', self.kinds())

    def test_wrong_password_three_times(self):
        self.start(max_attempts=3, fail_lock_count=10)
        c = self.client()
        for _ in range(3):
            c.read_until(b'Call: ')
            c.send(b'MD2SAW\r\n')
            c.read_until(b'Password: ')
            c.send(b'falsch\r\n')
        self.assertIsNotNone(c.read_until(b'Too many failed logins'))
        self.assertTrue(c.closed())
        self.assertEqual(self.kinds().count('login_fail:bad_pw'), 3)
        self.assertEqual(self.port.sessions, [])

    def test_unknown_blocked_off_same_answer(self):
        self.start(max_attempts=5, fail_lock_count=10)
        c = self.client()
        for call in (b'MD9XYZ', b'MD2BLK', b'MD3OFF'):
            c.read_until(b'Call: ')
            c.send(call + b'\r\n')
            self.assertIsNotNone(c.read_until(b'Password: '), call)   # no hint whether the call exists
            c.send(b'x\r\n')
            self.assertIsNotNone(c.read_until(b'Login incorrect.'), call)
        self.assertEqual([k for k in self.kinds() if k.startswith('login_fail')],
                         ['login_fail:unknown', 'login_fail:blocked', 'login_fail:off'])

    def test_call_block_list_with_security(self):
        sec = MagicMock(active=True)
        sec.accept.return_value = sec.check_data.return_value = True
        sec.allow.return_value = sec.allow_tx.return_value = True
        sec.is_active.return_value = True
        # R41 S6: sec.call_match(port_id, call with SSID) -> (state, entry)
        sec.call_match.side_effect = lambda port_id, call: (2, 'MD1CAL') if call.split('-')[0] == 'MD1CAL' else (0, '')
        sec.login_wait.return_value = sec.login_wait_ip.return_value = 0.0   # no brute force wait (T-a)
        self.port = FakePort()
        self.server = TelnetServer(self.port, user_db=FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: sec,
                                                           probe=fallback_probe))
        self.server.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'md1cal-2\r\n')                      # call-only user, but on the block list
        self.assertIsNotNone(c.read_until(b'Password: '))   # looks like any unknown call
        c.send(b'x\r\n')
        self.assertIsNotNone(c.read_until(b'Login incorrect.'))
        self.assertIn('login_fail:call_blocked', self.kinds())
        sec.call_match.assert_any_call(9, 'MD1CAL-2')
        self.assertTrue(self.wait(lambda: any(call.args[2] == 'call_blocked' for call in sec.report.call_args_list)))
        self.assertEqual(self.port.sessions, [])

    def test_call_block_list_without_security(self):
        old = POPT_CFG.get_block_list()
        POPT_CFG.set_block_list({9: {'MD1CAL': 1}})
        self.addCleanup(POPT_CFG.set_block_list, old)
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\r\n')
        c.read_until(b'Password: ')
        c.send(b'x\r\n')
        self.assertIsNotNone(c.read_until(b'Login incorrect.'))
        self.assertIn('login_fail:call_blocked', self.kinds())

    def test_guest_login(self):
        self.start(guest_login=True)
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD9XYZ\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertIn('login_ok:guest', self.kinds())

    def test_own_calls_refused_like_unknown(self):
        """L4: node call and our other station calls never log in - not as guest, not with access 'call'
        the sysop may have given them; same answer as an unknown call."""
        from unittest.mock import patch
        self.start(guest_login=True, max_attempts=5, fail_lock_count=10)
        self.server.auth._user_db.db[NODE] = SimpleNamespace(telnet_access='call', blocked=False,
                                                             telnet_pw_hash=None)
        with patch('ax25.ax25_ports.telnet.own_calls.own_station_calls', return_value={NODE, 'MD1OWN-2'}):
            self.assertEqual(self.server.auth.mode_of(NODE), 'reserved')
            self.assertEqual(self.server.auth.mode_of('MD1OWN-2'), 'reserved')
            self.assertEqual(self.server.auth.mode_of('MD1OWN-3'), 'reserved')  # guest: base call is ours (L3)
            c = self.client()
            for call in (NODE.encode(), b'md1own-2'):
                c.read_until(b'Call: ')
                c.send(call + b'\r\n')
                self.assertIsNotNone(c.read_until(b'Password: '), call)
                c.send(b'x\r\n')
                self.assertIsNotNone(c.read_until(b'Login incorrect.'), call)
        self.assertEqual([k for k in self.kinds() if k.startswith('login_fail')],
                         ['login_fail:reserved', 'login_fail:reserved'])
        self.assertEqual(self.port.sessions, [])

    def test_guest_refused_for_privileged_calls(self):
        """L3: no guest login for the base call of our stations, the BBS sysop, BBS forward partners
        and calls with sysop rights; same answer as an unknown call."""
        from unittest.mock import patch
        bbs = {'sysop': 'MD1SYS', 'fwd_bbs_cfg': {'MD1BOX-8': {}}}
        self.port = FakePort(guest_login=True)
        self.server = TelnetServer(self.port, user_db=FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: None,
                                                           probe=fallback_probe),
                                   sysop_rights=lambda call: call.split('-')[0] == 'MD1ADM')
        self.server.start()
        with patch('ax25.ax25_ports.telnet.own_calls.own_station_calls', return_value={NODE, 'MD1OWN-2'}), \
                patch.object(POPT_CFG, 'get_BBS_cfg', return_value=bbs):
            for call in ('MD1NOD-7', 'MD1OWN', 'MD1SYS-1', 'MD1BOX', 'MD1ADM-3'):
                self.assertEqual(self.server.auth.mode_of(call), 'reserved', call)
            self.assertEqual(self.server.auth.mode_of('MD9XYZ'), 'guest')
            self.assertEqual(self.server.auth.mode_of('MD1CAL'), 'call')     # sysop's own choice stays
            c = self.client()
            c.read_until(b'Call: ')
            c.send(b'MD1ADM-3\r\n')
            self.assertIsNotNone(c.read_until(b'Password: '))
            c.send(b'x\r\n')
            self.assertIsNotNone(c.read_until(b'Login incorrect.'))
        self.assertIn('login_fail:reserved', self.kinds())
        self.assertEqual(self.port.sessions, [])

    def test_guest_check_fail_safe(self):
        from unittest.mock import patch
        from ax25.ax25_ports.telnet import own_calls
        self.assertTrue(own_calls.guest_refused('MD9XYZ', lambda call: 1 / 0))
        with patch('ax25.ax25_ports.telnet.own_calls.own_station_calls', return_value=set()), \
                patch.object(POPT_CFG, 'get_BBS_cfg', return_value={}):
            self.assertFalse(own_calls.guest_refused('MD9XYZ', lambda call: False))
            self.assertFalse(own_calls.guest_refused('MD9XYZ'))
        self.assertTrue(own_calls.guest_refused(''))

    def test_own_calls_unreadable_refuses(self):
        """L4 fail-safe: config not readable -> refused."""
        from unittest.mock import patch
        from ax25.ax25_ports.telnet import own_calls
        with patch('ax25.ax25_ports.telnet.own_calls.own_station_calls', side_effect=RuntimeError('x')):
            self.assertTrue(own_calls.own_call('MD9XYZ'))
        self.assertTrue(own_calls.own_call('md1nod', 'MD1NOD'))
        self.assertFalse(own_calls.own_call(''))

    def test_guest_login_again_after_auto_entry(self):
        """T4: the first guest connect creates a user DB entry (AX25Conn); the guest must get in again.
        An access the sysop set to "off" stays closed."""
        from UserDB.UserDBmain import Client as UserEntry
        self.start(guest_login=True)
        self.assertEqual(UserEntry.telnet_access, '')                       # default: never configured
        self.server.auth._user_db.db['MD9XYZ'] = SimpleNamespace(telnet_access='', blocked=False,
                                                                 telnet_pw_hash=None)
        self.assertEqual(self.server.auth.mode_of('MD9XYZ'), 'guest')
        self.assertEqual(self.server.auth.mode_of('MD3OFF'), 'off')
        self.assertEqual(self.server.auth.mode_of('MD2BLK'), 'blocked')
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD9XYZ-2\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        self.assertIn('login_ok:guest', self.kinds())

    def test_idle_timeout_ignores_output(self):
        """T12: output (e.g. MONITOR) must not keep an idle session alive; only input counts."""
        self.start()
        self.port.telnet_cfg['idle_timeout'] = 1
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        session = self.port.sessions[0]
        end = time.time() + 2.5
        while time.time() < end and 'MD1CAL' not in self.port.closed:
            session.send(b'monitor line\r')
            time.sleep(0.1)
        self.assertIn('MD1CAL', self.port.closed)

    def test_login_input_sanitized_in_log(self):
        """T11: control characters / escape sequences and overlong input never reach logs, GUI or TNLOG."""
        from ax25.ax25_ports.telnet.access_log import format_entry
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'\x1b[2J\x1b]0;pwned\x07' + b'A' * 300 + b'\r\n')
        self.assertTrue(self.wait(lambda: any(e['k'] == 'login_fail' for e in self.log.recent(0))))
        entry = [e for e in self.log.recent(0) if e['k'] == 'login_fail'][0]
        self.assertLessEqual(len(entry['c']), 16)
        self.assertNotIn('\x1b', entry['c'] + format_entry(entry))
        self.assertNotIn('\x07', entry['c'])
        logged = self.log.log('rejected', 9, '192.0.2.1\x1b[31m', 'X\rY', reason='probe:\x1b' + 'z' * 500)
        self.assertEqual(logged['ip'], '192.0.2.1?[31m')
        self.assertEqual(logged['c'], 'X?Y')
        self.assertLessEqual(len(logged['d']['reason']), 80)

    def test_input_back_pressure(self):
        """T3: a client flooding lines faster than the port works them off is not read any further
        (TCP pushes back) until the port has processed the queued input."""
        from ax25.ax25_ports.telnet import telnet_server
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))
        session = self.port.sessions[0]
        line = b'x' * 99 + b'\r\n'
        total = 2000
        sender = threading.Thread(target=lambda: c.sock.sendall(line * total), daemon=True)
        sender.start()
        self.assertTrue(self.wait(lambda: session.read_paused))
        time.sleep(0.2)
        got = len(self.port.inputs)
        self.assertLess(got, total)
        self.assertLessEqual(session.input_queued, telnet_server.MAX_INPUT_QUEUED + 100 * 64)
        session.input_done(session.input_queued)               # the port worked everything off
        self.assertTrue(self.wait(lambda: len(self.port.inputs) > got))
        while len(self.port.inputs) < total and self.wait(lambda: session.read_paused or
                                                               len(self.port.inputs) >= total, 2):
            session.input_done(session.input_queued)
            time.sleep(0.02)
        self.assertEqual(len(self.port.inputs), total)          # nothing lost

    def test_already_connected(self):
        self.start()
        self.port.reserve_call('MD1CAL')
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\r\n')
        # no session holds the call (R42: a dropped one whose station still ends): the login waits for the
        # release (TAKEOVER_WAIT_SEC), then busy. Online elsewhere -> at once: test_telnet_busy_no_attempt_r42
        from ax25.ax25_ports.telnet.telnet_server import TAKEOVER_WAIT_SEC
        self.assertIsNotNone(c.read_until(b'Already connected.', timeout=TAKEOVER_WAIT_SEC + 5))
        self.assertIn('login_fail:busy', self.kinds())

    def test_limits_per_ip_and_total(self):
        self.start(max_per_ip=2, max_sessions=5)
        first = [self.client(), self.client()]
        for c in first:
            c.read_until(b'Call: ')
        third = self.client()
        self.assertIsNotNone(third.read_until(b'Too many connections'))
        self.assertTrue(third.closed())
        self.assertIn('rejected:limit_ip', self.kinds())

    def test_probe_closes_without_login(self):
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(c.closed())
        self.assertIn('rejected:probe:http', self.kinds())

    def test_faillock_without_security(self):
        self.start(max_attempts=10, fail_lock_count=3)
        c = self.client()
        for _ in range(3):
            c.read_until(b'Call: ')
            c.send(b'MD2SAW\r\n')
            c.read_until(b'Password: ')
            c.send(b'falsch\r\n')
        self.assertTrue(c.closed())
        again = self.client()
        self.assertTrue(again.closed())                  # locked IP: closed without a word
        self.assertIn('rejected:locked', self.kinds())

    def test_login_timeout(self):
        self.start(login_timeout=10)
        self.server._clock = lambda: time.monotonic() + 11 * (len(self.server._sessions) > 0)
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Login timeout'))
        self.assertTrue(c.closed())

    def test_telnet_client_negotiation_and_echo_off(self):
        self.start(echo_off=True)
        c = self.client()
        c.send(bytes((255, 253, 24, 255, 251, 31)))      # DO TTYPE, WILL NAWS
        c.read_until(b'Call: ')
        c.send(b'MD2SAW\r\x00')
        data = c.read_until(b'Password: ')
        self.assertIn(bytes((255, 251, 1)), data)         # WILL ECHO before the password
        c.send(b'geheim1\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> '))

    def test_client_disconnect_online(self):
        self.start()
        c = self.client()
        c.read_until(b'Call: ')
        c.send(b'MD1CAL\r\n')
        c.read_until(b'MD1NOD> ')
        c.close()
        self.assertTrue(self.wait(lambda: self.port.closed == ['MD1CAL']))

    def test_parallel_sessions(self):
        # fail_lock_count stays 3: 'Already connected' must never lock the IP
        self.start(max_sessions=20, max_per_ip=20)
        clients = [self.client() for _ in range(15)]
        for c in clients:
            c.read_until(b'Call: ')
            c.send(b'MD1CAL\r\n')
        self.assertTrue(self.wait(lambda: self.kinds().count('login_fail:busy') == 14))
        self.assertEqual(len(self.port.sessions), 1)


if __name__ == '__main__':
    unittest.main()


class TestTelnetEndToEnd(unittest.TestCase):
    """ Real TCP client -> TelnetServer -> TelnetPort -> AX25Conn -> node CLI and back. """
    PORT_ID = 6

    def setUp(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        setup_popt_cfg(self.PORT_ID, telnet={'station': NODE, 'max_attempts': 2})
        handler = make_handler()
        auth_entry = handler.userDB.get_entry('MD1CAL', add_new=True)
        telnet_auth.set_access(auth_entry, 'call')
        self.dir = tempfile.mkdtemp(prefix='popt_tn_e2e_')
        self.log = TelnetAccessLog(self.dir)

        def factory(port):
            return TelnetServer(port, access_log=self.log,
                                security=TelnetSecurity(port.port_id, port.telnet_cfg, get_security=lambda: None,
                                                        probe=fallback_probe))
        self.port = TelnetPort(self.PORT_ID, handler, server_factory=factory)
        self.port.set_block_incoming_conn(0)
        self.assertTrue(self.port.device_is_running)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            for conn in list(self.port.connections.values()):
                if hasattr(conn.rx_tx_buf_guiData, 'clear'):
                    conn.rx_tx_buf_guiData.clear()
            time.sleep(0.002)

    def tearDown(self):
        self.port.close_device()
        self._stop.set()
        self._thread.join(2)
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_login_node_cli_and_quit(self):
        client = Client(self.port.server.local_addr)
        try:
            self.assertIsNotNone(client.read_until(b'Call: '))
            client.send(b'md1cal\n')
            prompt = client.read_until(b')>')
            self.assertIsNotNone(prompt)
            self.assertIn(NODE.encode(), prompt)
            self.assertIn(b'\r\n', prompt)                     # CR from PoPT -> CR LF for the client
            client.send(b'?\n')
            self.assertIsNotNone(client.read_until(b'ROUTES'))
            client.send(b'BYE\n')
            self.assertTrue(client.closed(5))
        finally:
            client.close()
        end = time.time() + 3
        while time.time() < end and not any(e['k'] == 'logout' for e in self.log.recent(0)):
            time.sleep(0.02)
        kinds = [e['k'] for e in self.log.recent(0)]
        self.assertEqual(kinds[:2], ['connect', 'login_ok'])
        self.assertIn('logout', kinds)
        self.assertEqual(self.port.session_count(), 0)

    def test_unknown_user_never_reaches_node(self):
        client = Client(self.port.server.local_addr)
        try:
            client.read_until(b'Call: ')
            client.send(b'MD9XYZ\r\n')
            client.read_until(b'Password: ')
            client.send(b'x\r\n')
            client.read_until(b'Call: ')
            client.send(b'MD9XYZ\r\n')
            client.read_until(b'Password: ')
            client.send(b'x\r\n')
            self.assertIsNotNone(client.read_until(b'Too many failed logins'))
            self.assertTrue(client.closed())
        finally:
            client.close()
        self.assertEqual(self.port.connections, {})
        self.assertIsNone(self.port.server.auth._user_db.get_entry('MD9XYZ', add_new=False))


# ---------------------------------------------------------------------- no rest in POPT_CFG (CORE-96)
class TestSetupLeavesNoRest(unittest.TestCase):
    """ setup_popt_cfg used to leave its TELNET port (tuple address) and the station in the real POPT_CFG; later
    tests in other modules (cfg round trip, plain data of the facade) then saw them. """

    def snapshot(self):
        return copy.deepcopy(POPT_CFG.get_port_CFGs()), copy.deepcopy(POPT_CFG.get_stat_CFGs())

    def run_inner(self):
        """ Real tests that call the helper (setUp, test method, two ports), in their own result. """
        suite = unittest.TestSuite([TestTelnetPort('test_duplicate_call_reserved'),
                                    TestTelnetPort('test_station_without_node_cli')])
        result = unittest.TestResult()
        suite.run(result)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)

    def test_real_tests_leave_no_rest(self):
        before = self.snapshot()
        self.run_inner()
        self.assertEqual(self.snapshot(), before)

    def test_counter_check_without_cleanup_rest_stays(self):
        """ Proof that the check above sees the rest: without the restore the ports 7 and 8 stay. """
        before = self.snapshot()
        restores = []

        def keep(port_id, call):
            restores.append(_real_restorer(port_id, call))
            return lambda: None
        _real_restorer = _cfg_restorer
        globals()['_cfg_restorer'] = keep
        try:
            self.run_inner()
        finally:
            globals()['_cfg_restorer'] = _real_restorer
            after = self.snapshot()
            for restore in reversed(restores):
                restore()
        ports = set(after[0]) - set(before[0])
        self.assertTrue({7, 8} & set(after[0]))
        self.assertNotEqual(after, before, ports)
        self.assertEqual(self.snapshot(), before)

    def test_existing_entries_come_back(self):
        old_port = POPT_CFG.get_port_CFGs().get(7)
        old_stat = POPT_CFG.get_stat_CFGs().get(NODE)
        mine = getNew_port_cfg()
        mine.update(parm_PortNr=7, parm_PortName='OLD', parm_PortTyp='AXIP', parm_PortParm=('192.0.2.7', 10094))
        stat = getNew_station_cfg()
        stat.update(stat_parm_Call=NODE, stat_parm_cli='USER')
        undo = _cfg_restorer(7, NODE)
        self.addCleanup(undo)
        POPT_CFG.set_port_CFG_fm_id(7, mine)
        POPT_CFG.set_stat_CFG_fm_conf(stat)

        inner = unittest.TestCase()
        setup_popt_cfg(7, cli='NODE', case=inner)
        setup_popt_cfg(7, telnet={'station': NODE, 'max_attempts': 2}, case=inner)
        self.assertEqual(POPT_CFG.get_port_CFG_fm_id(7)['parm_PortTyp'], 'TELNET')
        inner.doCleanups()
        self.assertEqual(POPT_CFG.get_port_CFG_fm_id(7), mine)
        self.assertEqual(POPT_CFG.get_stat_CFG_fm_call(NODE)['stat_parm_cli'], 'USER')
        undo()
        self.assertEqual(POPT_CFG.get_port_CFGs().get(7), old_port)
        self.assertEqual(POPT_CFG.get_stat_CFGs().get(NODE), old_stat)

    def test_outside_of_a_test_no_cleanup_but_restore(self):
        before = self.snapshot()
        restore = _outside_call(9)
        self.assertEqual(POPT_CFG.get_port_CFG_fm_id(9)['parm_PortTyp'], 'TELNET')
        restore()
        self.assertEqual(self.snapshot(), before)


def _outside_call(port_id):
    """ Like a soak script: a thread without a TestCase on its stack. """
    out = []
    thread = threading.Thread(target=lambda: out.append(setup_popt_cfg(port_id)))
    thread.start()
    thread.join(5)
    return out[0]
