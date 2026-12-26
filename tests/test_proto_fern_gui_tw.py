"""
Fern-GUI protocol gui/1 (doc/protokolle/fern_gui.md, section 13, 23 test points): independent tests of DEV-Testwache,
written from the spec only (Security acceptance S3.0, 345e6856c).

What runs today: the wire form (point 1) and the core's checks for the origin 'net' that every network request goes
through (points 4 and 20: commands.check / commands.dispatch / queries.run_query with origin 'net'). Everything that
needs the gui listener, the NetClient or the login (points 2, 3, 5-18, 21-23) skips until those exist
(skipUnless with the reason); the bodies say what will be checked so the build can fill the harness.
Example values: 192.0.2.10 port 10093, calls MD1xxx.
"""
import importlib
import math
import socket
import time
import unittest
from types import SimpleNamespace

from log_assert import assert_no_logs


def _mod(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


wire = _mod('core.ui_port.wire')
commands = _mod('core.ui_port.commands')
queries = _mod('core.ui_port.queries')
clients = _mod('core.ui_port.clients')
roles = _mod('core.ui_port.roles')


def _net_built():
    """ the listener and the client side of gui/1 (S3.1): a NetClient class somewhere in core/ui_port or web """
    for name in ('core.ui_port.net_client', 'core.ui_port.netclient', 'web.gui_listener', 'core.ui_port.net'):
        mod = _mod(name)
        if mod is not None and hasattr(mod, 'NetClient'):
            return True
    return False


NET = _net_built()
NO_NET = 'gui/1 listener and NetClient not built yet (S3.1): needs login, token and a loopback connection'
FACADE = wire is not None and commands is not None and queries is not None and clients is not None


def _load_areas():
    areas = _mod('core.ui_port.areas')
    if areas is not None:
        areas.load()
    for name in ('core.ui_port.actions', 'core.ui_port.conn_port', 'core.ui_port.cfg_port', 'core.ui_port.chan_port',
                 'core.ui_port.state_port', 'core.ui_port.streams'):
        _mod(name)


# ============================================================================ 1. wire form (§7, wire.py)
@unittest.skipUnless(wire is not None, 'core/ui_port/wire.py not here')

# a viewer's own account only, no write to the station (S4, RECHTE>CORE-9 D, SECURITY>CORE-70): the own password
# with the old one; checked in tests/test_ui_port_net_admin_r69.py TestOwnPassword
VIEWER_OWN = {'gui.own_password_set': 'the login changes its own password with the old one'}

class T01WireForm(unittest.TestCase):
    def test_int_keys_and_nesting_round_trip(self):
        value = {1: 'a', 2: {3: [1, 2, {'x': {4: None}}]}, 'k': [True, 1.5, -7]}
        self.assertEqual(wire.loads(wire.dumps(value)), value)
        self.assertIsInstance(next(iter(wire.loads(wire.dumps({5: 1})))), int)

    def test_mixed_int_and_str_keys(self):
        value = {1: 'int', '1': 'str'}
        self.assertEqual(wire.loads(wire.dumps(value)), value)

    def test_nan_and_infinity_refused_both_ways(self):
        for bad in (math.nan, math.inf, -math.inf):
            with self.subTest(bad=bad):
                with self.assertRaises((ValueError, TypeError)):
                    wire.dumps({'x': bad})
        for text in ('{"x": NaN}', '{"x": Infinity}', '[-Infinity]'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    wire.loads(text)

    def test_size_limit_256_kib(self):
        limit = getattr(wire, 'MAX_TEXT_BYTES', 256 * 1024)
        self.assertEqual(limit, 256 * 1024)
        ok = '"' + 'a' * (limit - 2) + '"'
        self.assertEqual(len(wire.loads(ok)), limit - 2)
        with self.assertRaises(ValueError):
            wire.loads('"' + 'a' * (limit - 1) + '"')
        with self.assertRaises(ValueError):
            wire.loads(('"' + 'a' * limit + '"').encode())
        with self.assertRaises(ValueError):                   # multibyte: the limit is bytes, not characters
            wire.loads('"' + 'ä' * (limit // 2) + '"')

    def test_depth_limit(self):
        depth = getattr(wire, 'MAX_DEPTH', 32)
        self.assertEqual(wire.loads('[' * depth + ']' * depth), wire.loads('[' * depth + ']' * depth))
        for text in ('[' * (depth + 1) + ']' * (depth + 1), '[' * 100000, '{"a":' * (depth + 1) + '1' + '}' * (depth + 1)):
            with self.subTest(len=len(text)):
                with self.assertRaises(ValueError):
                    wire.loads(text)

    def test_brackets_in_strings_do_not_count(self):
        text = '["' + '[' * 1000 + '"]'
        self.assertEqual(wire.loads(text), ['[' * 1000])

    def test_broken_int_keys_refused(self):
        tag = getattr(wire, 'INT_KEYS', None)
        if tag is None:
            self.skipTest('no INT_KEYS tag name')
        for bad in ({tag: 'x'}, {tag: [[1]]}, {tag: [[1, 2, 3]]}, {tag: [[[1], 2]]}, {tag: [[1.5, 2]]}):
            with self.subTest(bad=bad):
                import json
                with self.assertRaises(ValueError):
                    wire.loads(json.dumps(bad))
        with self.assertRaises(TypeError):
            wire.dumps({tag: 1})                              # cannot travel, refused on the way out

    def test_not_utf8_and_not_text_refused(self):
        for bad in (b'"\xff\xfe"', 42, None, ['x']):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    wire.loads(bad)

    def test_not_plain_data_refused_on_the_way_out(self):
        with self.assertRaises(TypeError):
            wire.dumps({'x': object()})

    def test_every_error_class_round_trip(self):
        """ §7: the client gets the same class back; an unknown class becomes RuntimeError """
        names = ['QueryRefused', 'CommandRefused', 'QueryTimeout', 'JobFailed']
        new = ['AuthFailed', 'ProtocolMismatch', 'WireError', 'TooLarge', 'Refused', 'Unavailable']
        known = wire._error_classes()
        for name in names + [n for n in new if n in known]:
            with self.subTest(name=name):
                ex = known[name]('a text')
                back = wire.error_from_wire(wire.loads(wire.dumps(wire.error_to_wire(ex))))
                self.assertIs(type(back), known[name])
                self.assertEqual(str(back), 'a text')
        back = wire.error_from_wire({'error': 'KeyboardInterrupt', 'msg': 'x'})
        self.assertIs(type(back), RuntimeError)
        back = wire.error_from_wire({'error': 'SystemExit'})
        self.assertIs(type(back), RuntimeError)

    @unittest.skipUnless(NET, NO_NET)
    def test_transport_error_classes_exist(self):
        """ §7: AuthFailed, ProtocolMismatch, WireError, TooLarge, Refused, Unavailable are wire classes (S3.1) """
        known = wire._error_classes()
        for name in ('AuthFailed', 'ProtocolMismatch', 'WireError', 'TooLarge', 'Refused', 'Unavailable'):
            self.assertIn(name, known)


# ============================================================================ 4 and 20: the core's checks for 'net'
@unittest.skipUnless(FACADE, 'core/ui_port facade not here')
class T04T20NetChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _load_areas()

    def setUp(self):
        self.core = SimpleNamespace(ui_clients=clients.ClientRegistry(), ui_jobs=None, ui_snapshots=None)

    def client(self, role, origin='net'):
        return self.core.ui_clients.register(origin, role).id

    def test_registry_is_filled(self):
        self.assertGreater(len(commands.COMMANDS), 20)
        self.assertGreater(len(queries.QUERIES), 20)

    def test_t20_viewer_calls_every_command_refused(self):
        """ §5.2 viewer never writes: every registered command refused for a viewer over the net """
        cid = self.client('viewer')
        for name in sorted(commands.COMMANDS):
            if name in VIEWER_OWN:
                continue
            with self.subTest(name=name):
                with self.assertRaises(commands.CommandRefused):
                    commands.dispatch(self.core, 'net', 'viewer', name, {}, client=cid)
                cmd = commands.COMMANDS[name]
                if not cmd.local_only:
                    self.assertNotEqual(cmd.role, 'viewer', f'{name}: a command a viewer may run over the net')
        self.assertEqual(set(VIEWER_OWN) - set(commands.COMMANDS), set())

    def test_t20_role_check_comes_before_the_arguments(self):
        """ the refusal for a viewer names the role, not the arguments (nothing about the command is told) """
        for name in sorted(commands.COMMANDS):
            if name in VIEWER_OWN:
                continue
            with self.subTest(name=name):
                try:
                    commands.check('net', 'viewer', name, {'bogus': object()})
                except commands.CommandRefused as ex:
                    self.assertTrue('role' in str(ex) or 'local' in str(ex), str(ex))

    def test_t04_unknown_name_refused(self):
        cid = self.client('admin')
        for name in ('no.such.command', '', '../etc', 'chan.set_rnr ', 'CHAN.SET_RNR'):
            with self.subTest(name=name):
                with self.assertRaises(commands.CommandRefused):
                    commands.dispatch(self.core, 'net', 'admin', name, {}, client=cid)
                with self.assertRaises(queries.QueryRefused):
                    queries.run_query(self.core, 'net', 'admin', name, {}, client=cid)

    def test_t04_local_only_never_over_the_net(self):
        """ §8: local_only commands and queries are refused for 'net' below admin (also over loopback: the
            origin is fixed 'net'); every name with a LOCAL_ONLY_PREFIXES prefix is local_only. A network admin:
            S4 core_only (core/ui_port/net_admin.py, tests/test_ui_port_net_admin_r69.py) """
        cid = self.client('operator')
        prefixes = tuple(getattr(commands, 'LOCAL_ONLY_PREFIXES', ()))
        self.assertTrue(prefixes)
        seen = 0
        for name, cmd in sorted(commands.COMMANDS.items()):
            if name.startswith(prefixes):
                self.assertTrue(cmd.local_only, f'{name}: prefix but not local_only')
            if cmd.local_only:
                seen += 1
                with self.subTest(command=name):
                    with self.assertRaises(commands.CommandRefused) as cm:
                        commands.check('net', 'operator', name, {})
                    self.assertRegex(str(cm.exception), 'local|needs role')
        for name, q in sorted(queries.QUERIES.items()):
            if name.startswith(prefixes):
                self.assertTrue(q.local_only, f'{name}: prefix but not local_only (query)')
            if q.local_only:
                seen += 1
                with self.subTest(query=name):
                    with self.assertRaises(queries.QueryRefused) as cm:
                        queries.run_query(self.core, 'net', 'operator', name, {}, client=cid)
                    self.assertRegex(str(cm.exception), 'local|needs role')     # local_only or its role
        self.assertGreater(seen, 0)

    def test_t04_role_too_low_for_queries(self):
        for role in ('viewer', 'operator'):
            cid = self.client(role)
            for name, q in sorted(queries.QUERIES.items()):
                if commands.role_rank(q.role) > commands.role_rank(role) and not q.local_only:
                    with self.subTest(role=role, query=name):
                        with self.assertRaises(queries.QueryRefused) as cm:
                            queries.run_query(self.core, 'net', role, name, {}, client=cid)
                        self.assertIn('role', str(cm.exception))

    def test_t04_client_must_match_origin_and_role(self):
        """ M2: a client id is only valid with its own origin and role; unknown ids refused """
        viewer = self.client('viewer')
        local = self.client('admin', origin='local')
        name = next(n for n, c in commands.COMMANDS.items() if not c.local_only)
        for origin, role, cid in (('net', 'admin', viewer), ('net', 'admin', local), ('net', 'admin', 'net999'),
                                  ('net', 'admin', None), ('net', 'admin', ''), ('local', 'admin', viewer)):
            with self.subTest(origin=origin, role=role, cid=cid):
                with self.assertRaises(commands.CommandRefused):
                    commands.dispatch(self.core, origin, role, name, {}, client=cid)

    def test_t04_unknown_origin_and_role(self):
        with self.assertRaises(commands.CommandRefused):
            commands.check('lan', 'admin', next(iter(commands.COMMANDS)), {})
        with self.assertRaises(ValueError):
            self.core.ui_clients.register('net', 'root')
        with self.assertRaises(ValueError):
            self.core.ui_clients.register('lan', 'admin')

    def test_t04_wrong_arguments_and_choices(self):
        """ arguments are checked before anything runs: unknown argument, wrong type, a value outside choices """
        cid = self.client('admin')
        tested = 0
        for name, cmd in sorted(commands.COMMANDS.items()):
            if cmd.local_only:
                continue
            with self.subTest(name=name):
                with self.assertRaises(commands.CommandRefused):
                    commands.check('net', 'admin', name, {'zz_unknown_arg': 1})
                tested += 1
            for arg, allowed in (getattr(cmd, 'choices', None) or {}).items():
                with self.subTest(name=name, choice=arg):
                    with self.assertRaises(commands.CommandRefused):
                        commands.check('net', 'admin', name, {arg: 'zz-not-a-choice'})
        self.assertGreater(tested, 0)

    def test_t04_refusals_log_no_traceback(self):
        cid = self.client('viewer')
        name = next(iter(sorted(commands.COMMANDS)))
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            with self.assertRaises(commands.CommandRefused):
                commands.dispatch(self.core, 'net', 'viewer', name, {}, client=cid)

    @unittest.skipUnless(NET, 'S3.1 build: a command registered without a role counts as admin (§5.2 fail-closed); '
                              'today the default of commands.command() is operator')
    def test_t20_command_without_a_role_needs_admin(self):
        name = 'zz_tw.probe_without_role'
        commands.command(name)(lambda core: None)
        try:
            self.assertEqual(commands.COMMANDS[name].role, 'admin')
        finally:
            commands.COMMANDS.pop(name, None)


# ============================================================================ needs the gui listener (S3.1)
@unittest.skipUnless(NET, NO_NET)
class T02T03Contract(unittest.TestCase):
    """ the same rows against LocalClient and NetClient over loopback, the same answers and errors """

    def test_t02_snapshot_value_and_version(self):
        """ query of a snapshot: {ok, value, version}; version 0 before the first build """
        self.fail('fill the harness with the NetClient of S3.1')

    def test_t02_job_query_and_slow_query(self):
        """ job query answers within JOB_WAIT_S or QueryTimeout; slow: job_id, then job_done with result to the
            asking client only (at most 192 KiB, at most 2 unread) """
        self.fail('fill the harness with the NetClient of S3.1')

    def test_t03_call_job_done_only_to_the_sender(self):
        """ call: job_id, job_done to the sender's subscription only; a second GUI does not see it """
        self.fail('fill the harness with the NetClient of S3.1')


@unittest.skipUnless(NET, NO_NET)
class T05T09Events(unittest.TestCase):
    def test_t05_seq_without_gaps_bundle_250ms_wait_held(self):
        self.fail('S3.1: seq without gaps, a bundle at the latest 250 ms after the first event, wait held, empty')

    def test_t06_tail_30s_same_events_old_or_future_seq_resync(self):
        self.fail('S3.1: same seq within 30 s gives the same events; older or future seq -> resync')

    def test_t07_slow_reader_overflow_resync_core_goes_on(self):
        self.fail('S3.1: queue over events.QUEUE_MAX -> resync, the core round time measured, snapshots read again')

    def test_t08_versions_in_bundle_no_local_only_snapshot_changed(self):
        self.fail('S3.1: versions in each bundle; snapshot_changed never for local_only snapshots or above the role')

    def test_t09_start_order_never_loses_job_done(self):
        self.fail('S3.1: a command after step 3 of §6.5 never loses its job_done')


@unittest.skipUnless(NET, NO_NET)
class T10T13Login(unittest.TestCase):
    def test_t10_same_answer_and_time_order_ban_after_3(self):
        self.fail('S3.1: wrong password / unknown call / no GUI role / account off -> same answer and time order; '
                  'login_fail at Security; ban after 3 per hour; loopback: no ban, the account waits')

    def test_t11_token_refused_after_every_end(self):
        self.fail('S3.1: token on a second connection, after logout, password change, role change, account off, '
                  'remote off, core restart, idle_s, max_s -> refused')

    def test_t12_ticket_single_use_10s(self):
        self.fail('S3.1: ticket single use, 10 s, only with its token, same address; event connection only events; '
                  'a broken event connection ends no token')

    def test_t13_protocol_mismatch_and_popt_version_warn(self):
        self.fail('S3.1: no common proto -> ProtocolMismatch (409), no token; other popt_ver -> token and warn')


# ============================================================================ 14: proxy headers (Security-369)
try:
    from test_gui_listener_loopback_r66 import Env as _ListenerEnv
except Exception:          # the gui listener (R66) is not in this tree
    _ListenerEnv = None
PROXY = ('X-Forwarded-For', 'Forwarded', 'X-Real-IP', 'X-Forwarded-Host', 'X-Forwarded-Proto', 'Via')
FAKE_IP = '198.51.100.7'


@unittest.skipUnless(_ListenerEnv is not None, 'gui listener (web/gui_listener.py, R66) not here')
class T14Proxy(_ListenerEnv or unittest.TestCase):
    """ §2 (Security-369): a request with a proxy header (any of the six, any value, also empty) is refused before
        the body is read: 400 WireError, the connection closed, Security report http_bad / proxy_header, no audit,
        no login; the header's address is used for nothing """

    def refused(self, path, headers, body=None, token=None, raw=None):
        c = self.conn()
        status, b, r = self.send(c, 'POST', path, body, token=token, headers=headers, raw=raw)
        self.assertEqual(status, 400, (headers, b))
        self.assertEqual(b.get('error') if isinstance(b, dict) else b, 'WireError', headers)
        self.assertEqual((r.getheader('Connection') or '').lower(), 'close', 'the connection is closed')
        return c

    def test_every_header_any_value_on_login(self):
        values = (FAKE_IP, '', ' ', 'for=198.51.100.7', '127.0.0.1')
        for name in PROXY:
            for spelling in (name, name.lower(), name.upper()):
                for value in values:
                    with self.subTest(header=spelling, value=value):
                        self.refused('/gui/v1/login', {spelling: value},
                                     {'call': 'MD1GUI', 'password': 'x', 'proto': ['gui/1'], 'popt_ver': '',
                                      'client': 'tw'})
        self.assertEqual(self.acc.checked, [], 'a login on such a request never runs')
        self.assertFalse(self.sec.reports('login_fail'))

    def test_reported_http_bad_proxy_header_no_audit(self):
        before = len(self.sec.calls)
        self.refused('/gui/v1/login', {'X-Forwarded-For': FAKE_IP}, {})
        new = self.sec.calls[before:]
        bad = [c for c in new if c[0] == 'report' and c[3] == 'http_bad']
        self.assertEqual(len(bad), 1, new)
        self.assertEqual(bad[0][2], '127.0.0.1', 'reported with the TCP address')
        self.assertIn('proxy_header', repr(bad[0][4]))
        self.assertFalse([c for c in new if c[0] == 'audit'], 'no audit entry')
        self.assertNotIn(FAKE_IP, repr(self.sec.calls), 'the header address is used for nothing')

    def test_refused_before_the_body_is_read(self):
        """ Content-Length announced, body never sent: the answer comes at once, not after the body timeout """
        s = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(('POST /gui/v1/login HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json; '
                   'charset=utf-8\r\nContent-Length: 200000\r\nVia: 1.1 proxy\r\n\r\n' % self.port).encode())
        t0 = time.monotonic()
        head = s.recv(4096)
        self.assertLess(time.monotonic() - t0, 1.5, 'waited for the body')
        self.assertTrue(head.startswith(b'HTTP/1.1 400'), head[:40])

    def test_with_a_valid_token_also_refused_and_nothing_runs(self):
        ctl = self.conn()
        a = self.ok_login(ctl)
        c = self.conn()
        status, b, _ = self.send(c, 'POST', '/gui/v1/call', {'name': 'zzgui.mark', 'args': {'n': 5}}, a['token'],
                                 headers={'Forwarded': 'for=198.51.100.7'})
        self.assertEqual((status, b.get('error')), (400, 'WireError'))
        time.sleep(0.2)
        self.assertEqual(self.ran, [])
        self.assertFalse([x for x in self.sec.calls if x[0] == 'audit' and 'zzgui' in repr(x)])

    def test_without_header_same_request_goes(self):
        """ counter-case: the same login without a proxy header is checked """
        self.login(self.conn(), 'MD1GUI', 'x')
        self.assertEqual(self.acc.checked, ['MD1GUI'])

    def test_header_name_contains_but_differs_not_refused(self):
        """ only the six names: X-Forwarded-Fork or Via-Me are other headers """
        for name in ('X-Forwarded-Fork', 'Via-Me', 'X-Real-IPs'):
            with self.subTest(name=name):
                status, _, _ = self.send(self.conn(), 'POST', '/gui/v1/login',
                                         {'call': 'MD1GUI', 'password': 'x', 'proto': ['gui/1'], 'popt_ver': '',
                                          'client': 'tw'}, headers={name: 'x'})
                self.assertEqual(status, 401)


@unittest.skipUnless(NET, NO_NET)
class T14T18Transport(unittest.TestCase):
    def test_t14_origin_host_content_type(self):
        self.fail('S3.1: Origin -> 403; Host not on the list on 127.0.0.1 -> 403; other content type -> 415 '
                  '(proxy headers: T14Proxy below)')

    def test_t15_no_tls_off_loopback_and_key_file_mode(self):
        self.fail('S3.1: 192.0.2.10 without TLS -> listener does not start; key file readable by others -> no start')

    def test_t16_connection_and_body_limits(self):
        self.fail('S3.1: unauthenticated over the limit, 10 s login deadline, body > 256 KiB (413 before read), '
                  'chunked (411), no Content-Length (411), headers over the limits')

    def test_t17_raising_stub_per_check_path_refuses(self):
        self.fail('S3.1 MUSS 4: role, token, Security allow, host list raising -> refused, throttled log')

    def test_t18_no_secret_in_any_log_line(self):
        self.fail('S3.1: scan every log line of the whole run for token, password and ticket')


@unittest.skipUnless(NET, NO_NET)
class T21T22Data(unittest.TestCase):
    def test_t21_qso_masked_monitor_non_radio_admin_only(self):
        self.fail('S3.1: qso over the net masks own login answers and password lines; monitor entries of '
                  'non-radio ports only to admin')

    def test_t22_cfg_get_redact(self):
        self.fail('S3.1: cfg.get of an area without a redact entry -> refused; no secret; addresses only to admin')


@unittest.skipUnless(NET, NO_NET + '; point 23 is the S3.3 test stand run at 200 ms over the real listener')
class T23RunTime(unittest.TestCase):
    def test_t23_no_tk_wait_above_the_s33_limit(self):
        self.fail('S3.1: GUI groups and smoke at 200 ms: no wait in the Tk thread above the S3.3 report limit')


if __name__ == '__main__':
    unittest.main()
