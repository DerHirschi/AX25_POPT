import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import deque

from core.security import get_security, install, uninstall
from core.security.api import NullSecurity, SecurityAPI
from core.security.admin import SecurityAdmin
from core.security.bans import BanTable, NetSet, PERMANENT, norm_ip, norm_target
from core.security.calls import CallBlockList, IGNORE, REJECT
from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg
from core.security.detect import probe
from core.security.engine import SecurityEngine, MAX_WINDOWS

# documentation networks only (RFC 5737)
IP_A = '203.0.113.7'
IP_B = '198.51.100.9'
IP_C = '192.0.2.44'


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def add(self, sec):
        self.now += sec


def make_engine(clock, path, **cfg_changes):
    cfg = getNew_security_cfg()
    cfg['protect_private'] = False
    cfg.update(cfg_changes)
    block = {}

    def _set(new):
        block.clear()
        block.update(new)

    eng = SecurityEngine(cfg, path, call_cfg_get=lambda: block, call_cfg_set=_set,
                         port_ids=lambda: [0, 1], clock=clock)
    eng.block_list = block
    return eng


class TestBanTable(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.tab = BanTable(clock=self.clock)
        self.tab.set_params({'ban_base_min': 10, 'ban_factor': 2.0, 'ban_max_min': 60,
                             'ban_forget_days': 30, 'ban_permanent_after': 0})

    def test_increasing_ban_time(self):
        durations = []
        for _ in range(5):
            ban = self.tab.ban(IP_A)
            durations.append(ban['until'] - self.clock.now)
            self.clock.add(ban['until'] - self.clock.now + 1)
            self.tab.expire()
        self.assertEqual(durations, [600, 1200, 2400, 3600, 3600])   # capped at max 60 min

    def test_forget_resets_counter(self):
        ban = self.tab.ban(IP_A)
        self.clock.add(ban['until'] - self.clock.now + 31 * 86400)
        self.tab.expire()
        self.assertEqual(self.tab.ban(IP_A)['until'] - self.clock.now, 600)

    def test_permanent_after(self):
        self.tab.permanent_after = 2
        ban = self.tab.ban(IP_A)
        self.clock.add(ban['until'] - self.clock.now + 1)
        self.tab.expire()
        self.assertEqual(self.tab.ban(IP_A)['until'], PERMANENT)
        self.clock.add(10 ** 8)
        self.assertTrue(self.tab.is_banned(IP_A))

    def test_expiry_and_cidr(self):
        self.tab.ban('203.0.113.0/24', 100)
        self.assertTrue(self.tab.is_banned(IP_A))
        self.assertFalse(self.tab.is_banned(IP_B))
        self.clock.add(101)
        self.assertFalse(self.tab.is_banned(IP_A))      # expired at once, before expire()
        self.assertEqual(len(self.tab.expire()), 1)

    def test_extension_does_not_escalate(self):
        first = self.tab.ban(IP_A)
        second = self.tab.ban(IP_A)
        self.assertEqual(first['count'], second['count'])
        self.assertEqual(first['until'], second['until'])

    def test_roundtrip(self):
        self.tab.ban(IP_A, 100, reason='x')
        self.tab.ban(IP_B, 1000)
        data = json.loads(json.dumps(self.tab.to_dict()))
        self.clock.add(200)
        other = BanTable(clock=self.clock)
        other.set_params({'ban_base_min': 10, 'ban_factor': 2.0, 'ban_max_min': 60, 'ban_forget_days': 30})
        other.load_dict(data)
        self.assertFalse(other.is_banned(IP_A))         # expired: not loaded
        self.assertTrue(other.is_banned(IP_B))
        self.assertEqual(other.repeat_count(IP_A), 1)   # but remembered for the next duration

    def test_norm(self):
        self.assertEqual(norm_ip('::ffff:203.0.113.7'), IP_A)
        self.assertEqual(norm_target('203.0.113.7/32')[0], IP_A)
        self.assertEqual(norm_target('nonsense')[0], '')


class TestNetSet(unittest.TestCase):
    def test_contains(self):
        nets = NetSet([{'net': '198.51.100.0/24', 'note': 'lan'}, IP_A])
        self.assertTrue(nets.contains(IP_B))
        self.assertTrue(nets.contains(IP_A))
        self.assertFalse(nets.contains(IP_C))
        self.assertEqual(nets.note_of(IP_B), 'lan')


class TestConfig(unittest.TestCase):
    def test_normalize_and_validate(self):
        cfg = normalize_security_cfg({'ban_base_min': 0, 'rules': {'flood': {'mode': 'ban', 'pps': 5}},
                                      'protect': ['bad', IP_A], 'unknown': 1})
        self.assertEqual(cfg['ban_base_min'], 1)
        self.assertEqual(cfg['rules']['flood']['mode'], 'ban')
        self.assertEqual(cfg['protect'], [{'net': IP_A + '/32', 'note': ''}])
        self.assertNotIn('unknown', cfg)
        self.assertEqual(cfg['retention_days'], 360)          # decision 10
        self.assertEqual(cfg['rules']['axip_garbage']['mode'], 'warn')   # decision 2
        self.assertEqual(cfg['rules']['mcast_new_member']['mode'], 'off')  # decision 6
        errors = validate_security_cfg({'ban_base_min': 0, 'protect': ['bad']})
        self.assertEqual(len(errors), 2)


class TestDetect(unittest.TestCase):
    def test_probes(self):
        self.assertEqual(probe(b'GET / HTTP/1.1\r\nHost: x\r\n'), 'http')
        self.assertEqual(probe(b'\x16\x03\x01\x02\x00\x01\x00'), 'tls')
        self.assertEqual(probe(b'SSH-2.0-OpenSSH_9.6\r\n'), 'ssh')
        self.assertEqual(probe(b'hello world\r', expect='kiss'), 'text_on_kiss')
        self.assertEqual(probe(b'\xc0\x00\x96\x88\x84\xc0', expect='kiss'), '')
        self.assertEqual(probe(b'MD2SAW\rINFO\r', expect='text'), '')
        self.assertEqual(probe(b''), '')

    def test_r19f_long_http_request_line(self):
        long_post = b'POST /' + b'a' * 600 + b' HTTP/1.1\r\nHost: 127.0.0.1\r\n'
        self.assertEqual(probe(long_post, 'any'), 'http')                 # marker after byte 256
        self.assertEqual(probe(long_post, 'text'), 'http')
        self.assertEqual(probe(long_post, 'http'), '')                    # web server: expected
        cut = b'POST /' + b'a' * 400                                     # line not finished yet
        self.assertEqual(probe(cut, 'any'), 'http')
        self.assertEqual(probe(b'GET http://' + b'x' * 300, 'text'), 'http')
        # packet radio text stays harmless: short lines, and long lines without a request target
        self.assertEqual(probe(b'GET file.txt\r', 'text'), '')
        self.assertEqual(probe(b'GET /help\r', 'text'), '')
        self.assertEqual(probe(b'POST ' + b'hello ' * 60, 'text'), '')
        self.assertEqual(probe(b'CONNECT ' + b'x' * 300, 'text'), '')

    def test_r19f_socks(self):
        self.assertEqual(probe(b'\x05\x01\x00'), 'socks5')
        self.assertEqual(probe(b'\x05\x02\x00\x02'), 'socks5')              # 2 methods (was missed)
        self.assertEqual(probe(b'\x05\x03\x00\x01\x02'), 'socks5')
        self.assertEqual(probe(b'\x05\x01\x00\x05\x01\x00\x01\xc0\x00\x02\x01\x00\x50'), 'socks5')  # + request
        self.assertEqual(probe(b'\x04\x01\x00\x50\xc0\x00\x02\x01\x00'), 'socks4')
        # WA8DED host mode blocks (TNC>SECURITY-1): channel, info/cmd, length-1
        self.assertEqual(probe(b'\x05\x01\x00G'), '')
        self.assertEqual(probe(b'\x04\x01\x08C MD1ABC-1'), '')

    def test_socks4_exact_request(self):
        self.assertEqual(probe(b'\x04\x01\x00\x50\xc0\x00\x02\x01bot\x00'), 'socks4')
        self.assertEqual(probe(b'\x04\x01\x01\xbb\x00\x00\x00\x01\x00example.net\x00'), 'socks4')   # SOCKS4a
        # several WA8DED host mode blocks in one write (TNC>SECURITY-2)
        self.assertEqual(probe(b'\x04\x01\x00G\x04\x01\x00G\x04\x01\x00G'), '')
        self.assertEqual(probe(b'\x04\x01\x00G\x00\x01\x00G\x00\x01\x00G'), '')
        self.assertEqual(probe(b'\x04\x01\x00\x50\xc0\x00\x02\x01\x00more'), '')          # bytes after the end
        self.assertEqual(probe(b'\x04\x01\x01\xbb\x00\x00\x00\x01\x00\x00'), '')        # 4a without host


class EngineBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)

    def tearDown(self):
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def garbage(self, ip, num, step=1.0):
        for _ in range(num):
            self.eng.report('axip', ip, 'crc_error', port_id=3)
            self.clock.add(step)
        self.eng.pump()


class TestEngineRules(EngineBase):
    def test_warn_mode_alerts_only(self):
        self.garbage(IP_A, 20)
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.assertEqual(len(self.eng._alerts), 1)
        self.garbage(IP_A, 20)                                     # same window: no second alert
        self.assertEqual(len(self.eng._alerts), 1)

    def test_ban_mode(self):
        self.eng.rules['axip_garbage'].mode = 'ban'
        self.garbage(IP_A, 19)
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.garbage(IP_A, 1)
        self.assertTrue(self.eng.bans.is_banned(IP_A))
        self.assertFalse(self.eng.allow('axip', IP_A))
        self.assertFalse(self.eng.allow_tx('axip', IP_A))         # decision 5
        ban = self.eng.bans.get(IP_A)
        self.assertEqual(ban['rule'], 'axip_garbage')
        self.assertTrue(ban['evidence'])

    def test_window_expires(self):
        self.eng.rules['axip_garbage'].mode = 'ban'
        self.garbage(IP_A, 20, step=4.0)                           # 20 events over 80 s > 60 s window
        self.assertFalse(self.eng.bans.is_banned(IP_A))

    def test_protected_never_banned(self):
        self.eng.set_auto_protect([{'net': IP_A, 'note': 'link TEST'}])
        self.eng.rules['axip_garbage'].mode = 'ban'
        self.garbage(IP_A, 20)
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.assertTrue(self.eng._alerts[-1]['protected'])

    def test_protocol_probe_bans_at_once(self):
        self.eng.report('tnc_emu', IP_B, 'protocol_probe', port_id=1, proto='http')
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(IP_B))

    def test_login_ok_resets(self):
        self.eng.rules['login_fail'].mode = 'ban'
        for _ in range(4):
            self.eng.report('telnet', IP_C, 'login_fail', user='X')
        self.eng.report('telnet', IP_C, 'login_ok', user='X')
        self.eng.report('telnet', IP_C, 'login_fail', user='X')
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_C))

    def test_flood(self):
        self.eng.rules['flood'].mode = 'ban'
        for _ in range(12):
            for _ in range(60):
                self.eng.count('axip', IP_A, rx=100, port_id=3)
            self.clock.add(1)
            self.eng.tick()
        self.assertTrue(self.eng.bans.is_banned(IP_A))

    def test_disabled_allows_all(self):
        self.eng.ban(IP_A, 100)
        self.eng.apply_cfg(dict(self.eng.cfg, enabled=False))
        self.assertTrue(self.eng.allow('axip', IP_A))
        self.assertTrue(self.eng.allow_tx('axip', IP_A))

    def test_tx_block_switch(self):
        self.eng.ban(IP_A, 100)
        self.eng.apply_cfg(dict(self.eng.cfg, tx_block=False))
        self.assertTrue(self.eng.allow_tx('axip', IP_A))
        self.assertFalse(self.eng.allow('axip', IP_A))

    def test_whitelist(self):
        cfg = self.eng.cfg
        cfg['whitelist'] = {'tnc_emu': {'enabled': True, 'nets': [{'net': '198.51.100.0/24', 'note': ''}]}}
        self.eng.apply_cfg(cfg)
        self.assertTrue(self.eng.allow('tnc_emu', IP_B))
        self.assertFalse(self.eng.allow('tnc_emu', IP_A))
        self.assertTrue(self.eng.allow('axip', IP_A))             # other services unaffected

    def test_window_limit(self):
        for num in range(MAX_WINDOWS + 50):
            self.eng.report('axip', f'10.{num // 65536}.{num // 256 % 256}.{num % 256}', 'crc_error')
        self.eng.pump(10 ** 6)
        self.assertLessEqual(len(self.eng._windows), MAX_WINDOWS)

    def test_banned_hits_counted(self):
        self.eng.ban(IP_A, 100)
        for _ in range(5):
            self.eng.allow('axip', IP_A)
        self.eng.allow_tx('axip', IP_A)
        self.eng.tick()
        self.assertEqual(self.eng._hour['banned_hits'], 5)
        self.assertEqual(self.eng._hour['tx_blocked'], 1)


class TestCalls(EngineBase):
    def test_block_format_unchanged(self):
        self.eng.block_call('md2xyz-3', REJECT, ports='all', duration=60, reason='test')
        self.assertEqual(self.eng.block_list, {0: {'MD2XYZ': 2}, 1: {'MD2XYZ': 2}})
        self.assertEqual(self.eng.calls.state(1, 'MD2XYZ-5'), REJECT)
        self.eng.report('ax25', IP_A, 'call_blocked', port_id=1, call='MD2XYZ', action='reject')
        self.eng.pump()
        ent = [e for e in self.eng.calls.list() if e['port_id'] == 1][0]
        self.assertEqual((ent['hits'], ent['ips']), (1, [IP_A]))
        self.clock.add(61)
        self.eng.tick()
        self.assertEqual(self.eng.block_list, {0: {}, 1: {}})

    def test_legacy_entries_listed(self):
        calls = CallBlockList(lambda: {0: {'MD3OLD': IGNORE}}, lambda c: None)
        self.assertEqual(calls.list()[0]['source'], 'legacy')


class TestPersistence(unittest.TestCase):
    def test_start_stop_reload(self):
        path = tempfile.mkdtemp(prefix='popt_sec_')
        try:
            eng = make_engine(Clock(), path)
            eng.start()
            eng.ban(IP_A, 3600, reason='manual test')
            eng.report('axip', IP_B, 'crc_error', port_id=3)
            eng.stop()
            self.assertTrue(os.path.exists(os.path.join(path, 'bans.json')))
            names = os.listdir(path)
            self.assertTrue(any(n.startswith('events_') for n in names), names)
            self.assertTrue(any(n.startswith('actions_') for n in names), names)
            eng2 = make_engine(Clock(), path)
            eng2._load()
            self.assertTrue(eng2.bans.is_banned(IP_A))
            events = eng2.store.load_range('events', 0, 2_000_000_000, match=lambda e: e['kind'] == 'crc_error')
            self.assertEqual([e['ip'] for e in events], [IP_B])
            kinds = {e['kind'] for e in eng2.store.load_range('events', 0, 2_000_000_000)}
            self.assertEqual(kinds, {'crc_error', 'manual'})
        finally:
            shutil.rmtree(path, ignore_errors=True)


class TestApi(EngineBase):
    def test_null_and_install(self):
        uninstall()
        self.assertIsInstance(get_security(), NullSecurity)
        self.assertTrue(get_security().allow('axip', IP_A))
        api = SecurityAPI(self.eng, SecurityAdmin(self.eng))
        install(api)
        try:
            self.eng.ban(IP_A, 100)
            self.assertFalse(get_security().allow('axip', IP_A))
        finally:
            uninstall()

    def test_admin_protected_needs_force(self):
        admin = SecurityAdmin(self.eng)
        self.assertEqual(admin.protect_add('198.51.100.0/24', 'lan'), [])
        ban, err = admin.ban(IP_B, 100)
        self.assertIsNone(ban)
        self.assertIn('protected', err)
        # a network around a protected address needs force as well
        ban, err = admin.ban('198.51.0.0/16', 100)
        self.assertIsNone(ban)
        self.assertIn('198.51.100.0/24', err)
        self.assertTrue(admin.ban('203.0.113.0/24', 100)[0])
        ban, err = admin.ban(IP_B, 100, force=True)
        self.assertTrue(ban)
        self.assertNotEqual(admin.set_rule('flood', mode='nonsense'), [])
        self.assertEqual(admin.set_rule('flood', mode='ban', pps=10), [])
        self.assertEqual(self.eng.rules['flood'].pps, 10)

    def test_snapshot(self):
        self.garbage(IP_A, 3)
        snap = self.eng.publish_snapshot()
        self.assertEqual(snap['status']['events_1h'], 3)
        self.assertIn('traffic', snap)


class TestReview20261219(EngineBase):
    """ Findings of the coordinator review 2026-12-19 (S1-S10): each test rebuilds the trigger. """

    def test_s1_packet_radio_text_is_no_probe(self):
        for line in (b'connect DB0XYZ\r', b'Connect DB0XYZ via DB0ABC\r', b'CONNECT DB0XYZ\r',
                     b'get readme.txt\r', b'Get datei\r', b'GET\r', b'GET 12\r', b'post 5\r',
                     b'Put\r', b'OPTIONS\r', b'Head\r', b'delete 3\r', b'ssh-key?\r', b'Patch 1\r',
                     b'invite sip:x\r', b'ehlo there\r', b'EHLO DB0XYZ\r', b'connect x HTTP/1.1\r'):
            self.assertEqual(probe(line, 'text'), '', line)
            self.assertTrue(self.eng.check_data('pipe', IP_A, line, 'text', 1), line)
        self.assertEqual(probe(b'GET / HTTP/1.1\r\nHost: x\r\n', 'text'), 'http')
        self.assertEqual(probe(b'CONNECT example.org:443 HTTP/1.1\r\n', 'text'), 'http')
        self.assertEqual(probe(b'OPTIONS sip:x SIP/2.0\r\n', 'text'), 'sip')
        self.assertEqual(probe(b'PRI * HTTP/2.0\r\n', 'text'), 'http')
        self.assertEqual(probe(b'SSH-2.0-libssh\r\n', 'text'), 'ssh')
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.assertNotIn('protocol_probe', [e['kind'] for e in self.eng._events])

    def test_s2_probe_closes_only_in_ban_mode(self):
        http = b'GET / HTTP/1.1\r\nHost: x\r\n\r\n'
        for mode, closes in (('off', False), ('warn', False), ('ban', True)):
            self.eng.rules['protocol_probe'].mode = mode
            ip = {'off': IP_A, 'warn': IP_B, 'ban': IP_C}[mode]
            self.assertEqual(self.eng.check_data('pipe', ip, http, 'text', 1), not closes, mode)
            self.eng.pump()
            self.assertEqual(self.eng.bans.is_banned(ip), closes, mode)
            self.assertIn(ip, [e['ip'] for e in self.eng._events if e['kind'] == 'protocol_probe'], mode)
        self.assertEqual(make_engine(Clock(), self.dir).rules['protocol_probe'].mode, 'ban')   # default

    def test_a2_http_mode(self):
        # A2: the web server expects HTTP; https:// typed for the plain port must not ban the visitor
        self.assertEqual(probe(b'GET / HTTP/1.1\r\nHost: x\r\n', 'http'), '')
        self.assertEqual(probe(b'POST /api/login HTTP/1.1\r\n', 'http'), '')
        self.assertEqual(probe(b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n', 'http'), '')
        self.assertEqual(probe(b'\x16\x03\x01\x02\x00\x01\x00', 'http'), 'tls_on_plain')
        self.assertEqual(probe(b'CONNECT example.net:443 HTTP/1.1\r\n', 'http'), 'http_connect')
        self.assertEqual(probe(b'SSH-2.0-OpenSSH_9.6\r\n', 'http'), 'ssh')
        self.assertEqual(probe(b'GET / HTTP/1.1\r\n', 'any'), 'http')                 # other modes unchanged
        tls = b'\x16\x03\x01\x02\x00\x01\x00'
        self.assertFalse(self.eng.check_data('web_bbs', IP_A, tls, 'http', -1))       # closed, but no ban
        self.assertTrue(self.eng.check_data('web_bbs', IP_A, b'GET / HTTP/1.1\r\n', 'http', -1))
        self.assertFalse(self.eng.check_data('web_bbs', IP_B, b'CONNECT x:443 HTTP/1.1\r\n', 'http', -1))
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.assertTrue(self.eng.bans.is_banned(IP_B))                                 # protocol_probe: ban
        bad = [e for e in self.eng._events if e['kind'] == 'http_bad']
        self.assertEqual([(e['ip'], e['service']) for e in bad], [(IP_A, 'web_bbs')])
        self.assertEqual(self.eng.rules['http_abuse'].mode, 'warn')                    # user N47 F1

    def test_s3_manual_ban_while_worker_appends(self):
        eng = self.eng

        class MutatingDeque(deque):
            """ The worker appends while _evidence() walks the live events (CLI thread). """
            def __reversed__(self):
                for item in deque.__reversed__(self):
                    self.append({'n': 0, 't': 0, 'service': 'axip', 'ip': IP_B, 'kind': 'crc_error', 'port': 1})
                    yield item

        events = MutatingDeque(eng._events, maxlen=eng._events.maxlen)
        for num, kind in enumerate(('crc_error', 'decode_error')):
            events.append({'n': num, 't': num, 'service': 'axip', 'ip': IP_A, 'kind': kind, 'port': 1})
        eng._events = events
        ban = eng.ban(IP_A, 600, reason='SEC BAN from the CLI')     # RuntimeError before
        self.assertTrue(ban)
        self.assertEqual([e['kind'] for e in ban['evidence']], ['crc_error', 'decode_error'])

    def test_s4_minute_buffer_and_queue_are_bounded(self):
        from core.security import engine as engine_mod
        ips = [f'{net}.{host}' for net in ('192.0.2', '198.51.100', '203.0.113') for host in range(256)]
        for ip in ips:                                              # spoofed source addresses
            self.eng.report('axip', ip, 'crc_error', port_id=3)
        self.eng.pump(100000)
        self.assertLessEqual(len(self.eng._minute), engine_mod.MAX_MINUTE_KEYS + 1)
        self.assertEqual(self.eng._minute[('*', 'axip', 'crc_error', 3)][0], len(ips) - engine_mod.MAX_MINUTE_KEYS)
        old = engine_mod.MAX_QUEUE
        engine_mod.MAX_QUEUE = 10
        try:
            for _ in range(25):
                self.eng.report('axip', IP_A, 'crc_error', port_id=3)
        finally:
            engine_mod.MAX_QUEUE = old
        self.assertEqual(self.eng.dropped_events, 15)
        self.assertEqual(self.eng.publish_snapshot()['status']['dropped'], 15)

    def test_s4_s9_archive_writer_limit_and_survives_bad_records(self):
        from core.security import store as store_mod
        old = store_mod.MAX_EVENT_LINES_DAY
        store_mod.MAX_EVENT_LINES_DAY = 5
        store = self.eng.store
        try:
            store.start()
            store.put('events', {'t': 'not a time', 'ip': IP_A})          # raised in the writer before
            store.put('events', {'t': 1_800_000_000.0, 'ip': IP_A, 'odd': {1, 2}})   # not JSON: default=str
            for num in range(10):
                store.put('events', {'t': 1_800_000_000.0 + num, 'ip': IP_B, 'kind': 'crc_error'})
            store.put('actions', {'t': 1_800_000_000.0, 'action': 'ban', 'key': IP_B})
            store.stop()
        finally:
            store_mod.MAX_EVENT_LINES_DAY = old
        events = store.load_range('events', 0, 2_000_000_000)
        self.assertEqual(len(events), 5)
        self.assertEqual(len(store.load_range('actions', 0, 2_000_000_000)), 1)     # thread still alive
        self.assertGreaterEqual(store.dropped, 6)

    def test_s7_tick_while_port_threads_count(self):
        self.eng.ban('203.0.113.0/24', 3600)
        stop = threading.Event()
        errors = []

        def port_thread():
            num = 0
            while not stop.is_set():
                self.eng.allow('axip', f'203.0.113.{num % 250}')
                self.eng.allow_tx('axip', f'203.0.113.{num % 250}')
                self.eng.register_service(f's{num % 50}', port_id=num % 7)
                num += 1

        threads = [threading.Thread(target=port_thread) for _ in range(3)]
        for thread in threads:
            thread.start()
        try:
            for _ in range(200):
                try:
                    self.eng.tick()
                except RuntimeError as ex:
                    errors.append(ex)
        finally:
            stop.set()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])

    def test_s10_broken_bans_json(self):
        now = self.clock()
        data = {'history': [1, 2],                                     # wrong type
                'bans': [{'key': IP_A, 'until': now + 600, 'reason': 'ok'},
                         {'key': IP_B, 'reason': 'no until'},          # would become permanent
                         {'key': IP_C, 'until': 'soon'},
                         {'key': '192.0.2.45', 'until': now + 600, 'count': 'x'},
                         'nonsense', {'key': '192.0.2.46', 'until': None}]}
        self.eng.bans.load_dict(data)
        self.assertTrue(self.eng.bans.is_banned(IP_A))
        for ip in (IP_B, IP_C, '192.0.2.45', '192.0.2.46'):
            self.assertFalse(self.eng.bans.is_banned(ip), ip)
        self.eng.bans.load_dict({'history': {IP_A: {'count': 'x'}, IP_B: {'count': 2}}, 'bans': 'x'})
        self.eng.bans.load_dict([])


class TestNoTk(unittest.TestCase):
    def test_core_security_without_tkinter(self):
        code = ("import sys; sys.modules['tkinter'] = None\n"
                "import core.security, core.security.engine, core.security.admin, core.security.detect\n")
        tmp = tempfile.mkdtemp(prefix='popt_sec_notk_')
        try:
            env = dict(os.environ, PYTHONPATH=os.getcwd(), PYTHONDONTWRITEBYTECODE='1')
            res = subprocess.run([sys.executable, '-c', code], cwd=tmp, env=env, capture_output=True,
                                 timeout=120)
            self.assertEqual(res.returncode, 0, res.stderr.decode(errors='replace')[-2000:])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()


class TestRound3LoginPerService(unittest.TestCase):
    """ Round 3: login_fail is counted per service; login_ok resets only its own service. """
    IP = '203.0.113.40'

    def setUp(self):
        from core.security.config import getNew_security_cfg
        from core.security.engine import SecurityEngine
        self.dir = tempfile.mkdtemp(prefix='popt_sec_r3_')
        cfg = getNew_security_cfg()
        cfg['rules']['login_fail'].update(mode='ban', count=3, window=600)
        self.eng = SecurityEngine(cfg, self.dir)
        self.eng.protect.replace([])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def send(self, service, kind, n=1):
        for _ in range(n):
            self.eng.report(service, self.IP, kind)
        self.eng.pump()

    def test_services_counted_apart(self):
        self.send('prp', 'login_fail', 2)
        self.send('telnet', 'login_fail', 2)
        self.assertFalse(self.eng.bans.is_banned(self.IP))       # 2 + 2, not 4
        self.send('telnet', 'login_fail')
        self.assertTrue(self.eng.bans.is_banned(self.IP))
        self.assertIn('telnet', self.eng.bans.get(self.IP)['reason'])

    def test_login_ok_resets_only_its_service(self):
        self.send('prp', 'login_fail', 2)
        self.send('telnet', 'login_fail', 2)
        self.send('telnet', 'login_ok')                          # valid telnet login ...
        self.send('telnet', 'login_fail', 2)
        self.assertFalse(self.eng.bans.is_banned(self.IP))
        self.send('prp', 'login_fail')                           # ... does not reset the PRP series
        self.assertTrue(self.eng.bans.is_banned(self.IP))

    def test_series_rule_defaults(self):
        from core.security.rules import RULE_DEFS, SYS_FAIL_SERIES
        rule = RULE_DEFS['login_fail_series']
        self.assertEqual((rule['count'], rule['mode']), (1, 'warn'))
        self.assertEqual(SYS_FAIL_SERIES, 20)
        self.assertIn('login_fail_series', self.eng.rules)


class TestReviewS8MappedIPv6(unittest.TestCase):
    """ Review S8: a dual-stack socket reports '::ffff:a.b.c.d'; bans, whitelist, protection and the
        counters must treat it as the IPv4 address. """
    MAPPED = '::ffff:198.51.100.7'
    V4 = '198.51.100.7'

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_s8_')
        cfg = getNew_security_cfg()
        cfg['whitelist'] = {'tnc_emu': {'enabled': True, 'nets': [{'net': '192.0.2.0/24', 'note': ''}]}}
        self.eng = SecurityEngine(cfg, self.dir)
        self.eng.protect.replace([{'net': '203.0.113.0/24', 'note': 'lan'}])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_exact_and_net_ban(self):
        self.eng.bans.ban(self.V4, 10)
        self.eng.bans.ban('203.0.113.128/25', 10)
        self.assertTrue(self.eng.bans.is_banned(self.MAPPED))
        self.assertTrue(self.eng.bans.is_banned('::FFFF:203.0.113.200'))
        self.assertFalse(self.eng.allow('axip', self.MAPPED))
        self.assertFalse(self.eng.allow_tx('axip', self.MAPPED))
        self.assertFalse(self.eng.accept('telnet', self.MAPPED))
        self.assertEqual(self.eng._banned_hits, {self.V4: 2})

    def test_whitelist_and_protection(self):
        self.assertTrue(self.eng.is_whitelisted('tnc_emu', '::ffff:192.0.2.9'))
        self.assertFalse(self.eng.is_whitelisted('tnc_emu', self.MAPPED))
        self.assertTrue(self.eng.is_protected('::ffff:203.0.113.9'))

    def test_report_and_count_use_ipv4(self):
        self.eng.report('telnet', self.MAPPED, 'login_fail')
        self.eng.count('axip', self.MAPPED, rx=10)
        self.eng.pump()
        self.assertEqual(self.eng._events[-1]['ip'], self.V4)
        self.assertIn((self.V4, 'axip'), self.eng.traffic._second)     # key (ip, service) since R18 S1

    def test_ipv6_canonical_and_invalid(self):
        from core.security.bans import hot_ip
        self.eng.bans.ban('2001:db8::1', 10)
        self.assertTrue(self.eng.bans.is_banned('2001:DB8:0::1'))
        self.assertEqual(hot_ip('198.51.100.7'), '198.51.100.7')
        self.assertEqual(hot_ip('no:ip'), 'no:ip')
        self.assertEqual(hot_ip(None), None)


class TestRound3CmdLog(unittest.TestCase):
    """ Round 3 part 2: CLI command log (DEV-CLI B5a) -> cmd_unknown / cmd_denied, rule cmd_probe. """
    IP = '203.0.113.60'

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_cmd_')
        cfg = getNew_security_cfg()
        self.eng = SecurityEngine(cfg, self.dir)
        self.eng.protect.replace([])
        install(SecurityAPI(self.eng, SecurityAdmin(self.eng)))

    def tearDown(self):
        uninstall()
        shutil.rmtree(self.dir, ignore_errors=True)

    @staticmethod
    def event(res, ip='203.0.113.60', cmd='XYZZY', args='secret words'):
        return dict(time=0.0, port=2, ch=1, own='MD1AAA', peer='MD2BBB-3', cli_type='NODE', cmd=cmd,
                    args=args, res=res, sysop=False, ip=ip)

    def test_kinds_and_no_args(self):
        from core.security import on_cli_command
        for res in ('ok', 'ambiguous', 'unknown', 'denied'):
            on_cli_command(self.event(res))
        on_cli_command(self.event('unknown', ip='', cmd='A' * 40))      # radio user: statistics only
        self.eng.pump()
        got = [(e['service'], e['kind'], e['ip'], e['port'], e['detail'].get('cmd')) for e in self.eng._events]
        self.assertEqual(got, [('cli', 'cmd_unknown', self.IP, 2, 'XYZZY'), ('cli', 'cmd_denied', self.IP, 2, 'XYZZY'),
                               ('cli', 'cmd_unknown', '', 2, 'A' * 20)])
        self.assertFalse(any('secret' in str(e) for e in self.eng._events))

    def test_rule_cmd_probe(self):
        from core.security import on_cli_command
        from core.security.rules import RULE_DEFS
        self.assertEqual((RULE_DEFS['cmd_probe']['count'], RULE_DEFS['cmd_probe']['window'],
                          RULE_DEFS['cmd_probe']['mode']), (20, 600, 'warn'))
        for n in range(19):
            on_cli_command(self.event('unknown' if n % 2 else 'denied'))
        self.eng.pump()
        self.assertEqual(list(self.eng._alerts), [])
        on_cli_command(self.event('unknown'))
        self.eng.pump()
        self.assertEqual([a['rule'] for a in self.eng._alerts], ['cmd_probe'])
        self.assertFalse(self.eng.bans.is_banned(self.IP))

    def test_install_attaches_listener(self):
        import types
        import cli as cli_pkg
        from core.security import on_cli_command
        fake = types.ModuleType('cli.cli_cmd_log')
        fake.listeners = []
        fake.add_listener = lambda fn: fn in fake.listeners or fake.listeners.append(fn)
        fake.remove_listener = lambda fn: fn in fake.listeners and fake.listeners.remove(fn)
        old_mod, old_attr = sys.modules.get('cli.cli_cmd_log'), getattr(cli_pkg, 'cli_cmd_log', None)
        sys.modules['cli.cli_cmd_log'] = fake
        cli_pkg.cli_cmd_log = fake
        try:
            install(SecurityAPI(self.eng, SecurityAdmin(self.eng)))
            install(SecurityAPI(self.eng, SecurityAdmin(self.eng)))
            self.assertEqual(fake.listeners, [on_cli_command])
            uninstall()
            self.assertEqual(fake.listeners, [])
        finally:
            if old_mod is None:
                sys.modules.pop('cli.cli_cmd_log', None)
            else:
                sys.modules['cli.cli_cmd_log'] = old_mod
            if old_attr is None:
                if hasattr(cli_pkg, 'cli_cmd_log'):
                    del cli_pkg.cli_cmd_log
            else:
                cli_pkg.cli_cmd_log = old_attr
