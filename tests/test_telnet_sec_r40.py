"""
Telnet findings of the security hardening review R40 (SECURITY>TELNET-10).

MUSS-1: SecurityAPI.active is True even when the security system is switched off. The own FailLock asks
        sec.is_active(); off, missing or raising -> it locks (B-0318: never "no brake"). The login waits of the
        security system are asked in both states (SECURITY>TELNET-11).
MUSS-2: failed logins of all kinds go to the log book once per address and minute (bad_call, timeout come in
        internet speed); logins without password as well. Invalid calls count against the address wait.
SOLL-2: a FailLock lock also ends the open sessions of that address.
SOLL-3: IPv6 counts per /64.
SOLL-1: while a call is reserved on the port (login to end of the station) the user DB stores no entry for it
        (UserDB.hold_new on the base call, all SSIDs): the connection gets a volatile entry (SECURITY>TELNET-14),
        the real CLI works; an existing entry works as before; hold refused -> login refused with 'Too many
        connections' (fail closed), no login failure.

Example values only: calls MD..., IPs RFC 5737 / RFC 3849 (the clients themselves are 127.0.0.1).
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe, ip_group
from tests.test_telnet_bruteforce import WaitSecurity, Clock
from tests.test_telnet_security_matrix import _MatrixCase, LOOP
from tests import test_telnet_port as tp
from tests.test_telnet_port import FakeSession, USER, NODE

IP = '192.0.2.41'
BAD_CALL = 'MD1Ä'.encode()


class OffSecurity(WaitSecurity):
    """ A security system that is there (active = True) but switched off. """

    def __init__(self, on=False, raises=False, **kwargs):
        super().__init__(**kwargs)
        self.on, self.raises = on, raises

    def is_active(self):
        if self.raises:
            raise RuntimeError('is_active broken')
        return self.on


class NoIsActive(WaitSecurity):
    """ An older security system without is_active(). """

    def __getattr__(self, name):
        if name == 'is_active':
            raise AttributeError(name)
        return super().__getattr__(name)


class TestBrakeHook(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def hook(self, sec, clock=None):
        return TelnetSecurity(1, dict(fail_lock_count=2), clock=clock or time.time, get_security=lambda: sec,
                              probe=fallback_probe)

    def locks_after_two(self, h) -> bool:
        h.login_fail(IP, 'MD2SAW', 'bad_pw')
        return h.login_fail(IP, 'MD2SAW', 'bad_pw')

    def test_switched_off_own_faillock_locks(self):
        sec = OffSecurity(on=False, call_wait=45.0, ip_wait=45.0)
        h = self.hook(sec)
        self.assertTrue(h.external)
        self.assertFalse(h.braking)
        self.assertEqual(h.login_wait(IP, 'MD2SAW'), 45.0)          # its login brake works when off (c076366a)
        self.assertTrue(self.locks_after_two(h))
        self.assertEqual(h.admit(IP), 'locked')

    def test_switched_on_no_double_lock(self):
        h = self.hook(OffSecurity(on=True))
        self.assertTrue(h.braking)
        self.assertFalse(self.locks_after_two(h))

    def test_is_active_raises_or_missing_own_faillock_locks(self):
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertTrue(self.locks_after_two(self.hook(OffSecurity(on=True, raises=True))))
        self.assertTrue(self.locks_after_two(self.hook(NoIsActive())))

    def test_ip_wait(self):
        self.assertEqual(self.hook(OffSecurity(on=True, ip_wait=30.0)).ip_wait(IP), 30.0)
        self.assertEqual(self.hook(OffSecurity(on=False, ip_wait=30.0)).ip_wait(IP), 30.0)
        self.assertEqual(self.hook(OffSecurity(on=True)).ip_wait(IP), 0.0)          # no login_wait_ip at all
        self.assertEqual(TelnetSecurity(1, {}, get_security=lambda: None).ip_wait(IP), 0.0)

    def test_ip_wait_raises_local_brake(self):
        clock = Clock()
        h = self.hook(OffSecurity(on=True, ip_wait=0.0, broken=('login_wait_ip',)), clock=clock)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(h.ip_wait(IP), 0.0)
        self.assertTrue(self.locks_after_two(h))

    def test_lock_ends_open_sessions(self):
        h = self.hook(OffSecurity(on=False))
        self.assertTrue(h.rx_allowed(IP))
        self.locks_after_two(h)
        self.assertFalse(h.rx_allowed(IP))
        self.assertTrue(h.rx_allowed('192.0.2.42'))

    def test_ipv6_per_64(self):
        self.assertEqual(ip_group('192.0.2.41'), '192.0.2.41')
        self.assertEqual(ip_group('2001:db8:1:2:aaaa::1'), '2001:db8:1:2::/64')
        self.assertEqual(ip_group('kein-ip:'), 'kein-ip:')
        h = self.hook(None)
        h.login_fail('2001:db8:1:2::a', 'MD2SAW', 'bad_pw')
        self.assertTrue(h.login_fail('2001:db8:1:2::b', 'MD2SAW', 'bad_pw'))
        self.assertEqual(h.admit('2001:db8:1:2:ffff::c'), 'locked')
        self.assertEqual(h.admit('2001:db8:1:3::a'), '')


class TestServer(_MatrixCase):
    def bad_calls(self, c, n) -> bool:
        """ n invalid calls; True if the server answered 'try again' (address wait). """
        for _ in range(n):
            if c.read_until(b'Call: ', timeout=5) is None:
                return b'try again' in c.buf
            if c.read_until(b'try again', timeout=0.2) is not None:
                return True                               # sending now would reset the socket, the text is lost
            c.buf = b''
            c.send(BAD_CALL + b'\r\n')
        return False

    def test_switched_off_engine_still_brakes(self):
        """ MUSS-1 with the real engine: security.enabled False - the own FailLock locks the address. """
        self.engine()
        cfg = dict(self.eng.cfg)
        cfg['enabled'] = False
        self.eng.apply_cfg(cfg)
        self.start(max_attempts=1)
        for _ in range(3):                                            # fail_lock_count of FakePort
            c = self.login_password('falsch1')
            self.assertTrue(c.closed(5))
        self.assertIn(LOOP, self.server.security.faillock.locked_ips())
        c = self.client()
        self.assertTrue(c.closed(5))
        self.assertNotIn(b'Call: ', c.buf)

    def test_bad_calls_count_against_address(self):
        """ MUSS-2 with the real engine: invalid calls end in the address wait, no endless tries over new
        connections (max_attempts ends only one connection). """
        self.engine()
        self.start(max_attempts=10, fail_lock_count=100)
        for conn in range(5):
            c = self.login_call(BAD_CALL.decode())
            waits = self.bad_calls(c, 12)
            self.assertTrue(c.closed(5))
            if waits:
                break
        self.assertTrue(waits)
        self.assertGreaterEqual(conn, 1)                              # IP_FREE failures are not braked

    def test_logbook_one_line_per_address(self):
        self.start(with_security=False, max_attempts=10, fail_lock_count=100)
        with self.assertLogs('Logbook', level='INFO') as logs:
            c = self.login_call(BAD_CALL.decode())
            self.bad_calls(c, 9)                                       # 10 in all: max_attempts closes
            self.assertTrue(c.closed(5))
            for _ in range(3):
                c = self.login_call('MD1CAL')                          # login without password
                self.assertTrue(self.wait(lambda: self.port.sessions, 5))
                c.close()
                self.port.sessions.clear()
                self.port._reserved.clear()
        lines = [r.getMessage() for r in logs.records]
        self.assertEqual(len([m for m in lines if 'login failed' in m]), 1, lines)
        self.assertEqual(len([m for m in lines if 'logged in' in m]), 1, lines)
        self.assertNotIn('127.0.0.1', ' '.join(m for m in lines if 'logged in' in m))   # masked
        self.assertTrue(self.wait(lambda: len([e for e in self.log.recent(0)
                                               if (e.get('d') or {}).get('reason') == 'bad_call']) == 10))


class TestGuestHold(unittest.TestCase):
    """ SOLL-1 on the real port and the real UserDB (helpers of TestTelnetPort, its tests are not run again). """
    GUEST = 'MD9GST-3'
    PORT_ID = tp.TestTelnetPort.PORT_ID
    run_port = tp.TestTelnetPort.run_port
    run_port_until = tp.TestTelnetPort.run_port_until
    login = tp.TestTelnetPort.login

    def setUp(self):
        tp.TestTelnetPort.setUp(self)
        self.db = self.port.popt_handler.userDB

    def end(self, session):
        self.port.submit_client_closed(session)
        self.assertTrue(self.run_port_until(lambda: not self.port._stations and not self.port.connections))

    def test_guest_leaves_no_entry(self):
        self.assertIsNone(self.db.get_entry(self.GUEST, add_new=False))
        session = self.login(call=self.GUEST, mode='guest')
        self.assertIn(f'{self.GUEST}:{NODE}', self.port.connections)
        self.port.submit_input(session, b'?\r')
        self.run_port()
        self.assertIn(b'ROUTES', bytes(session.out))                  # the guest works as before
        conn_entry = self.port.connections[f'{self.GUEST}:{NODE}'].user_db_ent
        self.assertTrue(getattr(conn_entry, 'volatile', False))       # an object for the CLI, never stored
        for call in (self.GUEST, 'MD9GST', 'MD9GST-7'):               # base call held: every SSID
            self.assertIsNone(self.db.get_entry(call, add_new=False), call)
            self.assertTrue(getattr(self.db.get_entry(call, add_new=True), 'volatile', False), call)
        self.assertNotIn('MD9GST', self.db.db)
        self.assertNotIn(self.GUEST, self.db.db)
        self.end(session)
        self.assertFalse(self.port.is_reserved(self.GUEST))
        self.assertIsNone(self.db.get_entry(self.GUEST, add_new=False))
        entry = self.db.get_entry('MD9GST-7', add_new=True)               # released: a real entry again
        self.assertFalse(getattr(entry, 'volatile', False))

    def test_existing_entry_used_as_before(self):
        entry = self.db.get_entry(USER, add_new=True)
        session = self.login(call=USER, mode='password')
        self.assertIs(self.db.get_entry(USER, add_new=True), entry)
        self.end(session)

    def test_hold_refused_or_raising_refuses_the_login(self):
        with mock.patch.object(self.db, 'hold_new', return_value=False), self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(self.port.reserve_call(self.GUEST))
        self.assertFalse(self.port.is_reserved(self.GUEST))
        log_helpers._THROTTLE.reset()
        with mock.patch.object(self.db, 'hold_new', side_effect=RuntimeError('broken')), \
                self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(self.port.reserve_call(self.GUEST))
        self.assertFalse(self.port.is_reserved(self.GUEST))

    def test_release_exactly_once(self):
        with mock.patch.object(self.db, 'release_new', wraps=self.db.release_new) as release:
            self.assertTrue(self.port.reserve_call(self.GUEST))
            self.assertFalse(self.port.reserve_call(self.GUEST))       # busy: no second hold
            self.port.release_call(self.GUEST)
            self.port.release_call(self.GUEST)
        release.assert_called_once_with('MD9GST')
        self.assertFalse(getattr(self.db.get_entry(self.GUEST, add_new=True), 'volatile', False))
        self.assertTrue([key for key in self.db.db if key.startswith('MD9GST')])     # released: a real entry

    def test_refused_own_call_releases(self):
        session = FakeSession(NODE)
        session.mode = 'guest'
        self.assertTrue(self.port.reserve_call(NODE))
        self.port.submit_session(session)
        self.run_port()
        self.assertEqual(session.end_by, 'refused')
        self.assertFalse(self.db._is_held(NODE.split('-')[0]))


class TestServerHoldRefused(_MatrixCase):
    def test_full_user_db_refuses_without_login_failure(self):
        self.start(with_security=False)
        self.port.reserve_call = lambda call: False                   # the user DB holds no more calls
        c = self.login_call('MD1CAL')
        self.assertIsNotNone(c.read_until(b'Too many connections, try again later.', timeout=5))
        self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
        self.assertFalse(self.port.sessions)
        self.assertEqual(self.server.security.faillock._fails, {})    # no login failure counted


class MatchSecurity(OffSecurity):
    """ A switched on security system with call_match (R41 S6). """

    def __init__(self, match=None, **kwargs):
        super().__init__(on=True, **kwargs)
        self.match = match or (lambda port_id, call: (0, ''))
        self.reports = []

    def call_match(self, port_id, call):
        self.calls.append(('call_match', port_id, call))
        return self.match(port_id, call)

    def report(self, service, ip, kind, **detail):
        self.reports.append((kind, detail))


class TestCallMatchHook(unittest.TestCase):
    """ R41 S6 (SECURITY>TELNET-16): the call block list is read with sec.call_match. """

    def setUp(self):
        log_helpers._THROTTLE.reset()

    def hook(self, sec):
        return TelnetSecurity(9, {}, get_security=lambda: sec, probe=fallback_probe)

    def test_pattern_and_exact(self):
        table = {'MD2*': 2, 'MD1ABC': 1}

        def match(port_id, call):
            base = call.split('-')[0]
            if base in table:
                return table[base], base
            return (2, 'MD2*') if call.startswith('MD2') else (0, '')
        sec = MatchSecurity(match)
        h = self.hook(sec)
        self.assertEqual(h.call_block_state('md2abc-3'), 2)
        self.assertIn(('call_match', 9, 'MD2ABC-3'), sec.calls)             # with SSID: patterns like '*-15'
        self.assertEqual(h.call_block_state('MD1ABC-7'), 1)
        self.assertEqual(h.call_block_state('MD3ABC'), 0)
        h.call_blocked(IP, 'MD2ABC-3')
        h.call_blocked(IP, 'MD1ABC-7')
        self.assertEqual(sec.reports[0], ('call_blocked', dict(port_id=9, call='MD2ABC-3', action='reject',
                                                               pattern='MD2*')))
        self.assertNotIn('pattern', sec.reports[1][1])                       # exact entry: as before

    def test_broken_call_match_is_not_blocked(self):
        """ Same decision as call_state (SECURITY>TELNET-2 b): no login gate, 2 for all would refuse everyone. """
        sec = MatchSecurity(lambda port_id, call: 1 / 0)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.hook(sec).call_block_state('MD2ABC'), 0)
        log_helpers._THROTTLE.reset()
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.hook(MatchSecurity(lambda port_id, call: 'kaputt')).call_block_state('MD2ABC'), 0)

    def test_without_call_match_call_state_as_before(self):
        class Older(OffSecurity):
            def __getattr__(self, name):
                if name == 'call_match':
                    raise AttributeError(name)                   # a security system before R41
                return super().__getattr__(name)
        sec = Older(on=True)
        sec.call_state = lambda port_id, call: 2 if call == 'MD2ABC' else 0
        self.assertEqual(self.hook(sec).call_block_state('MD2ABC-3'), 2)


class TestCallPatternsServer(_MatrixCase):
    """ R41 S6 with the real engine and its CallBlockList. """

    def setUp(self):
        super().setUp()
        from core.security.calls import CallBlockList
        self.engine()
        self.block = {9: {'MD2*': 2}}
        self.eng.calls = CallBlockList(lambda: self.block, lambda new: None, port_ids=lambda: [9],
                                       own_calls=lambda: ['MD2OWN', NODE])

    def test_pattern_blocks_login_and_counts_at_the_pattern(self):
        self.start(max_attempts=5)
        c = self.login_password('x', call='MD2ABC-3')                      # looks like any unknown call
        self.assertIsNotNone(c.read_until(b'Login incorrect.', timeout=5))
        self.assertTrue(self.wait(lambda: any((e.get('d') or {}).get('reason') == 'call_blocked'
                                              for e in self.log.recent(0))))
        self.assertTrue(self.wait(lambda: (self.eng.pump() or True) and [
            e for e in self.eng.calls.list() if e['call'] == 'MD2*' and e.get('hits')], 5))

    def test_own_call_never_hit_by_pattern(self):
        self.block = {9: {'MD*': 2}}
        h = self.server_hook()
        self.assertEqual(h.call_block_state('MD2OWN'), 0)                    # own call: never a pattern hit
        self.assertEqual(h.call_block_state('MD2ABC'), 2)
        self.block = {9: {'MD2OWN': 2}}
        self.eng.calls.generation += 1
        self.assertEqual(h.call_block_state('MD2OWN'), 2)                    # exact entry of an own call: possible

    def test_without_pattern_nothing_changes(self):
        self.block = {9: {'MD1XYZ': 1}}
        self.start(max_attempts=5)
        c = self.login_call('MD1CAL')
        self.assertTrue(self.wait(lambda: self.port.sessions, 5))
        h = self.server.security
        self.assertEqual(h.call_block_state('MD1XYZ-5'), 1)
        self.assertEqual(h.call_block_state('MD1CAL'), 0)
        c.close()

    def server_hook(self):
        return TelnetSecurity(9, {}, get_security=lambda: self.sec, probe=fallback_probe)


if __name__ == '__main__':
    unittest.main()
