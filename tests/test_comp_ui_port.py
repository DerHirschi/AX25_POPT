"""
PRIO 92a: S2 facade of the online compression of one connection (core/ui_port/comp_port.py):
conn.comp_state, conn.comp_set - the same switch as the CLI command COMP (ConnComp.start/stop).
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_comp.conn_comp import ConnComp, PEER_OFF
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient
from core.ui_port import comp_port as CP
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract

SID = b'[PoPT-1.0-C$]'


def _conn(offered=True, family='sp'):
    comp = ConnComp(family_default=family)
    if offered:
        comp.peer_offers(SID)
    # a station called us: an operator may switch it (conn.comp_set checks the owner, SECURITY>CORE-94)
    return SimpleNamespace(comp=comp, user_db_ent=None, to_call_str='MD2ABC', is_incoming_conn=True)


def _core(conn=None):
    return fake_core({1: conn or _conn()})


class TestCompUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ui_port.comp_port'
    AREA = 'conn'
    SAMPLE_ARGS = {'ch_id': 1, 'on': False}

    def make_core(self):
        return _core()


class _Base(unittest.TestCase):

    def setUp(self):
        self.conn = self.make_conn()
        self.core = _core(self.conn)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def make_conn(self):
        return _conn()

    def _client(self, role='operator'):
        client = LocalClient(self.core, role=role)
        self.addCleanup(client.close)
        return client

    def _call(self, role='operator', **args):
        client = self._client(role)
        rec = []
        sub = client.subscribe(lambda kind, f: rec.append(f), kinds={'job_done'})
        job = client.call('conn.comp_set', **args)
        tasker_round(self.core)
        sub.drain()
        return next(f for f in rec if f.get('id') == job)

    def _state(self, ch_id=1):
        tasker_round(self.core)
        return self._client().query('conn.comp_state', ch_id=ch_id)



class TestCompSetOwner(_Base):
    """ SECURITY>CORE-94 (R72): below admin only on its own or incoming connections """
    def test_operator_refused_on_a_connection_of_admin(self):
        self.conn.is_incoming_conn = False
        with self.assertLogs('PoPT', 'WARNING'):
            done = self._call(ch_id=1, on=True)
        self.assertFalse(done['ok'])
        self.assertIn('only admin', done['error'])
        self.assertEqual(self.conn.comp.snapshot()['state'], 'off')
        self.assertTrue(self._call(role='admin', ch_id=1, on=True)['ok'])

class TestCompState(_Base):

    def test_fields_off(self):
        st = self._state()
        self.assertEqual((st['state'], st['on'], st['family'], st['peer_can'], st['saved_pct']),
                         ('off', False, 'sp', True, 0))
        self.assertIn('peer_allowed', st)
        self.assertIn('offers', st)

    def test_no_connection_or_no_comp(self):
        self.assertIsNone(self._state(ch_id=7))
        self.conn.comp = None
        self.assertIsNone(self._state())

    def test_peer_allowed_follows_settings(self):
        with mock.patch('ax25.ax25_comp.conn_comp.station_allows', return_value=PEER_OFF), \
                mock.patch('ax25.ax25_comp.conn_comp.offers_comp', return_value=False):
            st = self._state()
        self.assertEqual((st['peer_allowed'], st['offers']), (False, False))

    def test_unreadable_settings_fail_closed(self):
        with mock.patch('ax25.ax25_comp.conn_comp.station_allows', side_effect=OSError('x')), \
                mock.patch('ax25.ax25_comp.conn_comp._log_error') as log_error:
            st = self._state()
        log_error.assert_called()                   # offers_comp logs it (throttled in conn_comp)
        self.assertEqual((st['peer_allowed'], st['offers']), (False, False))

    def test_registered(self):
        q, c = QUERIES['conn.comp_state'], COMMANDS['conn.comp_set']
        self.assertEqual((q.role, q.local_only), ('operator', True))
        self.assertEqual((c.role, c.local_only, c.slow, c.result), ('operator', True, False, True))    # PRIO 108: local


class TestCompSet(_Base):

    def test_on_and_off_same_as_cli(self):
        done = self._call(ch_id=1, on=True)
        self.assertTrue(done['ok'], done)
        self.assertEqual((done['result']['state'], done['result']['family']), ('on', 'sp'))
        self.assertTrue(self.conn.comp.tx_waiting())            # '//COMP 1' queued, as COMP ON
        done = self._call(ch_id=1, on=False)
        self.assertTrue(done['ok'])
        self.assertEqual(done['result']['state'], 'off')
        self.assertEqual([c.args[:2] for c in self.sec.audit.call_args_list],
                         [('comp', 'comp_on'), ('comp', 'comp_off')])
        self.assertEqual(self.sec.audit.call_args_list[0].kwargs['result'], 'ok')

    def test_uses_conncomp_start_stop(self):
        with mock.patch.object(self.conn.comp, 'start', return_value='') as start, \
                mock.patch.object(self.conn.comp, 'stop', return_value='') as stop:
            self._call(ch_id=1, on=True, family='top')
            self._call(ch_id=1, on=False)
        start.assert_called_once_with('top', force=False, refuse_busy=True)
        stop.assert_called_once_with()

    def test_no_connection(self):
        done = self._call(ch_id=9, on=True)
        self.assertFalse(done['ok'])
        self.assertIn('no connection', done['error'])
        self.sec.audit.assert_not_called()

    def test_unknown_family_refused_before_run(self):
        with self.assertRaises(CommandRefused):
            self._client().call('conn.comp_set', ch_id=1, on=True, family='zip')
        self.assertFalse(self.conn.comp.tx_waiting())

    def test_viewer_refused(self):
        with self.assertRaises(CommandRefused):
            self._client('viewer').call('conn.comp_set', ch_id=1, on=True)

    def test_error_in_switch_audited_as_error(self):
        with mock.patch.object(self.conn.comp, 'start', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', 'ERROR'):
            done = self._call(ch_id=1, on=True)
        self.assertFalse(done['ok'])
        self.assertEqual(self.sec.audit.call_args.kwargs['result'], 'error')


class TestCompSetPeerWithout(_Base):
    """ the peer has not offered //COMP: SP is refused (counter-check: the CLI COMP forces it) """

    def make_conn(self):
        return _conn(offered=False)

    def test_sp_refused(self):
        done = self._call(ch_id=1, on=True)
        self.assertFalse(done['ok'])
        self.assertIn('has not offered', done['error'])
        self.assertFalse(self.conn.comp.tx_waiting())           # nothing queued for the peer
        self.assertEqual(self.sec.audit.call_args.kwargs['result'], 'refused')
        st = self._state()
        self.assertEqual((st['state'], st['on']), ('err', False))     # the reason stays readable
        self.assertIn('has not offered', st['error'])

    def test_counter_force_would_switch(self):
        self.assertEqual(self.conn.comp.start('sp', force=True), '')     # what COMP of the peer does
        self.assertTrue(self.conn.comp.tx_waiting())


class TestCompSetBusy(_Base):
    """ SOLL (Security PRIO 92a): no switching on while a pipe, a BBS forward or a file transfer runs """

    def make_conn(self):
        conn = _conn()
        conn.busy = True
        conn.comp._busy = lambda: conn.busy
        return conn

    def test_on_refused_with_reason(self):
        done = self._call(ch_id=1, on=True)
        self.assertFalse(done['ok'])
        self.assertIn('file transfer', done['error'])
        self.assertFalse(self.conn.comp.tx_waiting())
        self.assertEqual(self.sec.audit.call_args.kwargs['result'], 'refused')

    def test_counter_not_busy_switches(self):
        self.conn.busy = False
        self.assertTrue(self._call(ch_id=1, on=True)['ok'])

    def test_off_always_acts(self):
        self.conn.busy = False
        self._call(ch_id=1, on=True)
        self.conn.busy = True
        done = self._call(ch_id=1, on=False)
        self.assertTrue(done['ok'])
        self.assertEqual(done['result']['state'], 'off')


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestSwitchRace(unittest.TestCase):
    """ MUSS (Security PRIO 92a): start() in the core tasker, payload() in the port thread. Forced interleaving: the
        port thread asks for a frame right after the link set TX on, before '//COMP 1' is queued """

    def _race(self, comp):
        link = comp.links['sp']
        tx_set, go = threading.Event(), threading.Event()
        orig = link.start

        def slow_start(force=False):
            outs = orig(force)          # TX is on now, the control line is not queued yet
            tx_set.set()
            go.wait(2.0)
            return outs

        link.start = slow_start
        switch = threading.Thread(target=comp.start, args=('sp',), daemon=True)
        switch.start()
        self.assertTrue(tx_set.wait(2.0))
        frames = []
        port = threading.Thread(target=lambda: frames.append(bytes(comp.payload(256, lambda n: b'hello\r'))),
                                daemon=True)
        port.start()
        port.join(0.3)
        waited = port.is_alive()
        go.set()
        switch.join(2.0)
        port.join(2.0)
        return waited, frames[0]

    def test_control_line_first(self):
        comp = _conn().comp
        waited, frame = self._race(comp)
        self.assertTrue(waited)                         # the port thread waited for the switch
        self.assertIn(b'//COMP 1', frame)               # the announcement goes first, plain

    def test_counter_without_lock_packed_first(self):
        comp = _conn().comp
        comp._lock = _NoLock()
        waited, frame = self._race(comp)
        self.assertFalse(waited)
        self.assertNotIn(b'//COMP 1', frame)            # the race: a packed frame before the announcement
        self.assertNotEqual(frame, b'hello\r')


def _free_elsewhere(lock) -> bool:
    """ can another thread take the lock now """
    got = []

    def take():
        if lock.acquire(blocking=False):
            got.append(True)
            lock.release()
    th = threading.Thread(target=take)
    th.start()
    th.join(1.0)
    return bool(got)


class TestLockKann(unittest.TestCase):
    """ Security KANN (PRIO 92a): busy check and switch under one lock; notices only after the lock is free """

    def test_busy_checked_under_the_lock(self):
        comp = _conn().comp
        seen = []
        comp._busy = lambda: seen.append(_free_elsewhere(comp._lock)) or False
        self.assertEqual(comp.start('sp', refuse_busy=True), '')
        self.assertEqual(seen, [False])                 # held by the switch while busy was asked

    def test_counter_busy_refuses_and_cli_path_does_not_ask(self):
        comp = _conn().comp
        comp._busy = mock.Mock(return_value=True)
        self.assertIn('file transfer', comp.start('sp', refuse_busy=True))
        self.assertFalse(comp.tx_waiting())
        comp._busy.reset_mock()
        self.assertEqual(comp.start('sp'), '')          # COMP of the CLI: no busy check, as before
        comp._busy.assert_not_called()

    def test_notice_after_the_lock(self):
        free = []
        comp = ConnComp(notice=lambda text: free.append((text, _free_elsewhere(comp._lock))))
        comp.peer_offers(SID)
        comp.start('sp')
        comp.stop()
        self.assertTrue(free)                           # counter-check: the notices still come
        self.assertTrue(all(ok for _text, ok in free), free)

    def test_notice_error_never_breaks(self):
        comp = ConnComp(notice=mock.Mock(side_effect=RuntimeError('gui gone')))
        comp.peer_offers(SID)
        with mock.patch('ax25.ax25_comp.conn_comp._log_error') as log_error:
            self.assertEqual(comp.start('sp'), '')
        log_error.assert_called()


if __name__ == '__main__':
    unittest.main()
