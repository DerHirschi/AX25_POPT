"""
D6/S1 part 2 (KOORDINATION NETROM-72, DEV-AX25 AX25>NETROM-7/8): an L4 session no longer changes
the state of its linked AX25Conn from a foreign thread. It asks the port loop:
conn.request_link_disco(reason) and conn.request_cli_state(state, text, prompt, unlink).
Until DEV-AX25's side is in ai-dev the old direct calls stay as a fallback (getattr).
The other way round, session.request('disco') / conn_disco() without a circuit from the port
thread run in the core thread (engine.post_session_call / end_session).
"""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import threading
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom.l4_session import NetRomL4Session
from tests import test_routing_sim as S


class NewConn:
    """AX25Conn with DEV-AX25's D6 requests: records, changes nothing itself."""
    def __init__(self):
        self.requests = []
        self.cli = SimpleNamespace(change_cli_state=lambda s: self.requests.append(('direct', s)))

    def request_link_disco(self, reason):
        self.requests.append(('link_disco', reason, threading.current_thread().name))

    def request_cli_state(self, state, text='', prompt=False, unlink=False):
        self.requests.append(('cli_state', state, text, prompt, unlink))


class OldConn:
    """AX25Conn before D6: only the direct calls."""
    def __init__(self, l3_state=5, with_cli=True):
        self.calls = []
        self.l3_state_id = l3_state
        self.tx_buf_rawData = SimpleNamespace(buffer_write=lambda b: self.calls.append(('tx', bytes(b))))
        if with_cli:
            self.cli = SimpleNamespace(change_cli_state=lambda s: self.calls.append(('state', s)),
                                       send_output=lambda t, env_vars=False: self.calls.append(('out', t)),
                                       send_prompt=lambda: self.calls.append(('prompt',)))
        else:
            self.cli = None

    def set_T1(self, stop=False):
        self.calls.append(('T1', stop))

    def change_l3_state(self, state):
        self.calls.append(('l3', state))

    def conn_disco(self):
        self.calls.append(('disco',))

    def del_link(self):
        self.calls.append(('del_link',))


def fake_session(link, **extra):
    cm = SimpleNamespace(del_link=lambda uid: None)
    fake = SimpleNamespace(is_link=True, LINK_Connection=link, uid='NR-1', cli_uplink=True,
                           _popt_handler=SimpleNamespace(connection_manager=cm), to_call_str='MD2NOD',
                           dest_alias='', net_label='NET/ROM', sent=[], gui=[])
    fake.del_link = lambda: NetRomL4Session.del_link(fake)
    fake.send_to_link = lambda data: fake.sent.append(bytes(data))
    fake.send_sys_Msg_to_gui = lambda text: fake.gui.append(text)
    fake._dest_str = lambda: NetRomL4Session._dest_str(fake)
    fake._node_str = lambda user: 'NODE:MD1NOD'
    fake._request_cli_state = NetRomL4Session._request_cli_state
    for key, value in extra.items():
        setattr(fake, key, value)
    return fake


class TestToTheAX25Side(unittest.TestCase):
    def test_link_disco_asks_the_port_loop(self):
        link = NewConn()
        fake = fake_session(link)
        NetRomL4Session.link_disco(fake)
        self.assertEqual(link.requests[0][:2], ('link_disco', 'l4 end'))
        self.assertIsNone(fake.LINK_Connection)
        self.assertFalse(fake.is_link)

    def test_link_disco_fallback_old_conn(self):
        for state, expect in ((2, [('T1', True), ('l3', 0)]), (5, [('disco',)])):
            link = OldConn(l3_state=state)
            fake = fake_session(link)
            NetRomL4Session.link_disco(fake)
            self.assertEqual(link.calls, expect)
            self.assertIsNone(fake.LINK_Connection)

    def test_connected_asks_for_cli_state_5(self):
        link = NewConn()
        fake = fake_session(link)
        NetRomL4Session.on_netrom_connected(fake)
        self.assertEqual(link.requests, [('cli_state', 5, '', False, False)])
        self.assertTrue(fake.sent[0].startswith(b'\r*** Connected to MD2NOD'))

    def test_connected_fallback(self):
        link = OldConn()
        fake = fake_session(link)
        NetRomL4Session.on_netrom_connected(fake)
        self.assertEqual(link.calls, [('state', 5)])

    def test_return_to_node_cli(self):
        link = NewConn()
        fake = fake_session(link)
        NetRomL4Session._return_cli_user(fake, 'failure')
        self.assertEqual(link.requests, [('cli_state', 1, '\r*** Failure with MD2NOD\r', True, True)])
        self.assertIsNone(fake.LINK_Connection)

    def test_return_to_node_cli_fallback_order(self):
        link = OldConn()
        fake = fake_session(link)
        NetRomL4Session._return_cli_user(fake, '')
        self.assertEqual(link.calls, [('del_link',), ('state', 1), ('out', '\r*** Reconnected to NODE:MD1NOD\r'),
                                      ('prompt',)])

    def test_return_without_cli_fallback(self):
        link = OldConn(with_cli=False)
        fake = fake_session(link)
        NetRomL4Session._return_cli_user(fake, 'busy')
        self.assertEqual(link.calls, [('del_link',), ('tx', b'\r*** Busy from MD2NOD\r')])


class Recorder:
    """Session that records in which thread conn_disco()/the end ran."""
    def __init__(self):
        self.seen = []
        self.end_pending = False
        self._disconnected = False
        self.circuit = None

    def conn_disco(self):
        self.seen.append(('conn_disco', threading.current_thread().name))

    def on_netrom_disconnect(self, reason=''):
        self.seen.append(('end', reason, threading.current_thread().name))


class TestFromTheAX25Side(unittest.TestCase):
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.eng = S.make_engine('AAA', 'NODEA', [])

    def in_thread(self, fnc):
        t = threading.Thread(target=fnc, name='Port')
        t.start()
        t.join(5)

    def test_request_runs_in_the_core_thread(self):
        rec = Recorder()
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: True)
        self.in_thread(lambda: self.eng.post_session_call(rec, 'conn_disco'))
        self.assertEqual(rec.seen, [])
        self.eng.dispatch_sessions()
        self.assertEqual(rec.seen, [('conn_disco', threading.current_thread().name)])

    def test_request_without_core_runs_at_once(self):
        rec = Recorder()
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: False)
        self.in_thread(lambda: self.eng.post_session_call(rec, 'conn_disco'))
        self.assertEqual(rec.seen, [('conn_disco', 'Port')])

    def test_session_request_disco(self):
        seen = []
        fake = SimpleNamespace(_get_engine=lambda: self.eng, conn_disco=lambda: seen.append('disco'))
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: True)
        self.in_thread(lambda: NetRomL4Session.request(fake, 'disco'))
        self.assertEqual(seen, [])
        self.eng.dispatch_sessions()
        self.assertEqual(seen, ['disco'])
        with self.assertRaises(ValueError):
            NetRomL4Session.request(fake, 'reboot')

    def test_conn_disco_without_circuit_from_the_port_thread(self):
        rec = Recorder()
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: True)
        fake = SimpleNamespace(_disconnected=False, end_pending=False, circuit=None, _get_engine=lambda: self.eng)
        self.in_thread(lambda: NetRomL4Session.conn_disco(fake))
        self.assertTrue(fake.end_pending)
        # the connect still queued for the worker is not made any more
        self.eng._handle(('l4_connect', fake, 'CCC', 'MD8TES'))
        self.assertIsNone(fake.circuit)
        self.assertEqual(self.eng.l4.active(), [])

    def test_end_session_without_core(self):
        rec = Recorder()
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: False)
        self.in_thread(lambda: self.eng.end_session(rec, 'local'))
        self.assertEqual(rec.seen, [('end', 'local', 'Port')])



def bare_session(engine, cli_calls, link=None):
    """Real NetRomL4Session methods on a session built without __init__ (no port, no CLI setup)."""
    session = NetRomL4Session.__new__(NetRomL4Session)
    cm = SimpleNamespace(del_link=lambda uid: cli_calls.append(('cm_del_link', uid)))
    session._popt_handler = SimpleNamespace(connection_manager=cm, get_routing_engine=lambda: engine)
    session.uid, session.LINK_Connection, session.is_link = 'NR-1', link, link is not None
    session._disconnected, session.end_pending, session.circuit = False, False, None
    rec = (lambda name: (lambda *a, **k: cli_calls.append((name, threading.current_thread().name) + a)))
    session.cli = SimpleNamespace(change_cli_state=rec('state'), send_output=rec('out'), send_prompt=rec('prompt'))
    session.conn_disco = lambda: cli_calls.append(('conn_disco', threading.current_thread().name))
    return session


class TestSessionAsLinkedSide(unittest.TestCase):
    """DEV-AX25 f5d741a9: AX25Conn.link_disco tells a linked side through request_link_disco /
    request_cli_state / request_unlink when it has them. The L4 session has them and does the work in the
    core thread, never in the port thread of the AX25Conn."""
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.eng = S.make_engine('AAA', 'NODEA', [])
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: True)
        self.calls = []
        self.session = bare_session(self.eng, self.calls, link=object())

    def in_port_thread(self, fnc):
        t = threading.Thread(target=fnc, name='Port')
        t.start()
        t.join(5)

    def test_back_to_node_cli_in_the_core_thread(self):
        self.in_port_thread(lambda: self.session.request_cli_state(1, prompt=True, unlink=True))
        self.assertEqual(self.calls, [])                    # nothing in the port thread
        self.eng.dispatch_sessions()
        me = threading.current_thread().name
        self.assertEqual(self.calls, [('cm_del_link', 'NR-1'), ('state', me, 1), ('prompt', me)])
        self.assertIsNone(self.session.LINK_Connection)
        self.assertFalse(self.session.is_link)

    def test_cli_state_with_text_order(self):
        self.session.request_cli_state(5, text='hello', prompt=False)
        self.eng.dispatch_sessions()
        self.assertEqual([c[0] for c in self.calls], ['state', 'out'])
        self.assertEqual(self.calls[1][2], 'hello')

    def test_cli_state_after_the_end_is_dropped(self):
        self.session.request_cli_state(1, prompt=True)
        self.session.end_pending = True                     # circuit ended before the core thread ran
        self.eng.dispatch_sessions()
        self.assertEqual(self.calls, [])

    def test_link_disco_ends_the_session_in_the_core_thread(self):
        self.in_port_thread(lambda: self.session.request_link_disco('link ended', unlink=True))
        self.assertEqual(self.calls, [])
        self.eng.dispatch_sessions()
        self.assertEqual(self.calls, [('cm_del_link', 'NR-1'), ('conn_disco', threading.current_thread().name)])

    def test_unlink(self):
        self.in_port_thread(self.session.request_unlink)
        self.assertEqual(self.calls, [])
        self.eng.dispatch_sessions()
        self.assertEqual(self.calls, [('cm_del_link', 'NR-1')])

    def test_from_the_core_thread_at_once(self):
        """Called in the core thread itself (e.g. a local link session in cron()): done at once, in
        the order of the caller, not one round later."""
        self.eng.core_task()                                # this thread is the core thread now
        self.assertTrue(self.eng.in_core_thread())
        self.session.request_cli_state(1, prompt=True)
        me = threading.current_thread().name
        self.assertEqual(self.calls, [('state', me, 1), ('prompt', me)])
        seen = []
        t = threading.Thread(target=lambda: seen.append(self.eng.in_core_thread()), name='Port')
        t.start()
        t.join(5)
        self.assertEqual(seen, [False])

    def test_without_core_at_once(self):
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: False)
        self.in_port_thread(lambda: self.session.request_link_disco('x'))
        self.assertEqual(self.calls, [('conn_disco', 'Port')])

    def test_without_engine_at_once(self):
        session = bare_session(None, self.calls)
        self.assertTrue(session.request_cli_state(1, prompt=True))
        self.assertEqual([c[0] for c in self.calls], ['state', 'prompt'])

    def test_order_with_other_session_events(self):
        """Requests and L4 data of the same session keep their order."""
        seen = []
        self.session.receive_netrom_data = lambda data, link_done=False: seen.append(('data', data))
        self.session.cli.change_cli_state = lambda s: seen.append(('state', s))
        self.eng._post_session(self.session, 'data', (b'a', False))
        self.session.request_cli_state(1)
        self.eng._post_session(self.session, 'data', (b'b', False))
        self.eng.dispatch_sessions()
        self.assertEqual(seen, [('data', b'a'), ('state', 1), ('data', b'b')])

    def test_dev_ax25_link_disco_uses_them(self):
        """The duck typing of DEV-AX25 (getattr(link, 'request_link_disco'/'request_cli_state')) finds them."""
        for name in ('request_link_disco', 'request_cli_state', 'request_unlink'):
            self.assertTrue(callable(getattr(self.session, name, None)), name)



def _ax25conn():
    try:
        from ax25.ax25_l3.ax25Connection import AX25Conn
    except Exception:       # pragma: no cover - import order of a stripped test copy
        return None
    return AX25Conn if hasattr(AX25Conn, '_end_linked_side') else None


@unittest.skipIf(_ax25conn() is None, 'needs DEV-AX25 D6 (feature/ax25 f5d741a9)')
class TestWithRealAX25ConnHelpers(unittest.TestCase):
    """Together with DEV-AX25: their link_disco helpers, called in a port thread, reach the session
    through its request_* methods; the work is done in the core thread."""
    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        self.eng = S.make_engine('AAA', 'NODEA', [])
        self.eng.popt = SimpleNamespace(core_tasker_running=lambda: True)
        self.calls = []
        self.session = bare_session(self.eng, self.calls, link=object())

    def run_in_port_thread(self, fnc):
        t = threading.Thread(target=fnc, name='Port')
        t.start()
        t.join(5)
        self.assertEqual(self.calls, [])
        self.eng.dispatch_sessions()

    def test_end_linked_side(self):
        conn = _ax25conn()
        self.run_in_port_thread(lambda: conn._end_linked_side(self.session, 'link ended', unlink=True))
        self.assertEqual(self.calls, [('cm_del_link', 'NR-1'), ('conn_disco', threading.current_thread().name)])

    def test_linked_cli_state(self):
        conn = _ax25conn()
        self.run_in_port_thread(lambda: conn._linked_cli_state(self.session, 1, prompt=True, unlink=True))
        me = threading.current_thread().name
        self.assertEqual(self.calls, [('cm_del_link', 'NR-1'), ('state', me, 1), ('prompt', me)])


if __name__ == '__main__':
    unittest.main()


class TestLinkRxErrorThrottled(unittest.TestCase):
    """LOGS>NETROM-6: a linked side whose rx_to_link fails on every L4 frame writes the ERROR (with
    traceback) once per minute and error type, not once per frame; the data still goes on."""

    def test_once_per_window(self):
        from cfg.log_helpers import _THROTTLE
        from cfg.logger_config import logger
        from core.routing.engine import RoutingEngine
        _THROTTLE.reset(('l4_link_rx', 'RuntimeError'))
        self.addCleanup(_THROTTLE.reset, ('l4_link_rx', 'RuntimeError'))
        eng = RoutingEngine(popt_handler=None)
        posted = []
        eng._post_session = lambda session, kind, arg=None: posted.append((kind, arg))

        def broken(data):
            raise RuntimeError('link side gone')
        cir = SimpleNamespace(session=SimpleNamespace(rx_to_link=broken))
        with self.assertLogs(logger, 'ERROR') as logs:
            for _ in range(5):
                eng.l4_deliver(cir, b'x')
        self.assertEqual(len(logs.records), 1)
        self.assertIsNotNone(logs.records[0].exc_info)
        self.assertEqual(posted, [('data', (b'x', False))] * 5)
