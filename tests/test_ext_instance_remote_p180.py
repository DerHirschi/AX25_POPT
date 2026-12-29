"""
The remote Direwolf monitor (KOORDINATION>DIREWOLF-49, SECURITY>DIREWOLF-35): ext.instance from the net.
* every log line, last_error and note: secrets '***' always (Dire Wolf's APRS-IS login 'user <call> pass <code>',
  the IGLOGIN line, 'password=x'), also for an admin with the standing gate;
* addresses (IPv4/IPv6 with port, host names) as in error texts (SECURITY>DIREWOLF-36): plain with the switch
  gui.error_addresses_plain on (default), with it off '***' without a gate and plain with standing; a read error of
  the switch counts as off; paths and port numbers stay;
* locally the answer is as the manager has it;
* since >= 0: the new lines after a sequence number, masked the same way.
The lines are those a real Dire Wolf 1.6 wrote with an IGate login (ws2 / pi1, -d i), rebuilt with MD<n>xxx, an
RFC 5737 address and a made-up passcode.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from unittest import mock

from core.ext_process import ext_ui_port
from core.ext_process.manager import LogEntry, LogSlice
from core.ui_port import leaks

CODE = '24680'
ADDR = '192.0.2.7'
HOST = 'rotate.aprs.example.net'
LOG = [
    f'Now connected to IGate server {ADDR} ({ADDR})',
    f'Check server status here http://{ADDR}:14501',
    f'[rx>ig] user MD1IGT pass {CODE} vers Dire-Wolf 1.6',
    '[ig] # logresp MD1IGT verified, server T2TEST',
    f'IGLOGIN MD1IGT {CODE}',
    f'Connect to IGate server {HOST} failed. password=geheim7',
    'Line 10: /home/md1igt/dw/direwolf.conf: KISSPORT 8001',
    f'IPv6 [2001:db8::7]:10093 and passcode {CODE}',
]
SECRETS = (CODE, 'geheim7')
ADDRESSES = (ADDR, HOST, '2001:db8::7')
STATE = {'name': 'dw1', 'state': 'running', 'pid': 4711, 'last_error': f'login user MD1IGT pass {CODE} to {ADDR}',
         'note': f'IGate {HOST}:14580 pw: geheim7', 'restarts': 0}


class _Inst:
    def snapshot(self):
        return dict(STATE)

    def get_log(self, lines):
        return list(LOG)[-lines:] if lines else []

    def get_log_since(self, seq, limit=None):
        entries = tuple(LogEntry(i + 1, 1, 'info', text) for i, text in enumerate(LOG) if i + 1 > seq)
        entries = entries[:limit] if limit is not None else entries
        return LogSlice(entries[-1].seq if entries else seq, entries, 0, False)


class _Mgr:
    def get_instance(self, name):
        return _Inst() if name == 'dw1' else None


class TestMaskLine(unittest.TestCase):
    def test_secrets_always(self):
        for plain in (False, True):
            for line in LOG:
                with self.subTest(line=line, plain=plain):
                    got = ext_ui_port.mask_line(line, plain)
                    for secret in SECRETS:
                        self.assertNotIn(secret, got)

    def test_passcode_every_form(self):
        """ SECURITY>DIREWOLF-37: also 'passcode: n' and 'passcode=n' """
        for line in (f'passcode: {CODE}', f'passcode={CODE}', f'Passcode {CODE}', f'PASSCODE:{CODE}', f'pass={CODE}',
                     f'pass {CODE}', f'pass: {CODE}', f'passcode = -{CODE}', f"login 'passcode': '{CODE}'",
                     f'"passcode":"{CODE}"', f'IGLOGIN MD1IGT {CODE}', f'user MD1IGT pass {CODE} vers x'):
            for plain in (False, True):
                with self.subTest(line=line, plain=plain):
                    got = ext_ui_port.mask_line(line, plain)
                    self.assertNotIn(CODE, got)
                    self.assertIn(leaks.REDACTED, got)

    def test_addresses_without_gate(self):
        got = [ext_ui_port.mask_line(line) for line in LOG]
        for addr in ADDRESSES:
            self.assertNotIn(addr, ' '.join(got))
        self.assertIn('/home/md1igt/dw/direwolf.conf: KISSPORT 8001', got[6])     # paths and ports stay
        self.assertEqual(got[3], LOG[3])                                            # nothing to mask

    def test_addresses_plain_with_gate(self):
        got = ' '.join(ext_ui_port.mask_line(line, True) for line in LOG)
        for addr in ADDRESSES:
            self.assertIn(addr, got)
        self.assertIn(f'pass {leaks.REDACTED} vers', got)
        self.assertIn(f'IGLOGIN MD1IGT {leaks.REDACTED}', got)


class TestQuery(unittest.TestCase):
    def setUp(self):
        from core.ui_port import queries
        from test_ui_port_s2_facade import fake_core
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_ext_process = lambda: _Mgr()
        self.queries = queries
        from core.ui_port import net_admin
        real = net_admin.error_addresses_plain
        self.switch = {'value': False}          # gui.error_addresses_plain; most tests: off, None: the real reader
        patch = mock.patch.object(net_admin, 'error_addresses_plain',
                                  side_effect=lambda: real() if self.switch['value'] is None else self.switch['value'])
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, origin, plain=None, **args):
        from core.ui_port.clients import registry
        rec = registry(self.core).register(origin, 'admin')
        rec.plain = plain
        return self.queries.run_query(self.core, origin, 'admin', 'ext.instance', dict(name='dw1', **args),
                                      client=rec.id)

    @staticmethod
    def texts(got):
        out = list(got['log']) + [got['state']['last_error'], got['state']['note']]
        out += [e[3] for e in (got.get('slice') or {}).get('entries', ())]
        return ' '.join(out)

    def test_remote_without_gate(self):
        for args in ({}, {'since': 0}, {'since': 2}):
            with self.subTest(args=args):
                text = self.texts(self.ask('net', **args))
                for word in SECRETS + ADDRESSES:
                    self.assertNotIn(word, text)
                self.assertIn('/home/md1igt/dw/direwolf.conf: KISSPORT 8001', text)      # path and port stay

    def test_remote_standing(self):
        for args in ({}, {'since': 0}):
            with self.subTest(args=args):
                text = self.texts(self.ask('net', plain=True, **args))
                for word in ADDRESSES:
                    self.assertIn(word, text)
                for word in SECRETS:
                    self.assertNotIn(word, text)

    def test_switch_on_addresses_plain(self):
        self.switch['value'] = True
        for args in ({}, {'since': 0}):
            with self.subTest(args=args):
                text = self.texts(self.ask('net', **args))
                for word in ADDRESSES:
                    self.assertIn(word, text)
                for word in SECRETS:
                    self.assertNotIn(word, text)

    def test_switch_read_error_counts_as_off(self):
        from cfg.popt_config import POPT_CFG
        from core.ui_port import net_admin
        self.switch['value'] = None
        # net_admin's throttled warning is process-wide: not used up here (test_ui_port_s2_security expects it)
        with mock.patch.object(POPT_CFG, 'get_web_cfg', side_effect=RuntimeError('cfg')), \
                mock.patch.object(net_admin, 'log_throttled') as warned:
            self.assertFalse(net_admin.error_addresses_plain())
            text = self.texts(self.ask('net'))
            self.assertTrue(warned.called)
        for word in SECRETS + ADDRESSES:
            self.assertNotIn(word, text)
        with mock.patch.object(POPT_CFG, 'get_web_cfg', return_value={'gui': {}}):
            self.assertIn(ADDR, self.texts(self.ask('net')))        # default: on

    def test_local_unchanged(self):
        got = self.ask('local')
        self.assertEqual(got['log'], LOG)
        self.assertEqual(got['state'], STATE)
        got = self.ask('local', since=5)
        self.assertEqual([e[0] for e in got['slice']['entries']], [6, 7, 8])
        self.assertEqual(got['log'], LOG[5:])

    def test_since_slice(self):
        got = self.ask('net', since=3, lines=2)
        sl = got['slice']
        self.assertEqual((sl['next_seq'], sl['skipped'], sl['reset']), (5, 0, False))
        self.assertEqual([e[:3] for e in sl['entries']], [[4, 1, 'info'], [5, 1, 'info']])
        self.assertEqual(sl['entries'][1][3], f'IGLOGIN MD1IGT {leaks.REDACTED}')

    def test_unknown_client_counts_as_remote(self):
        self.assertEqual(ext_ui_port._remote_view(self.core, 'nobody'), (True, False))
        with mock.patch('core.ui_port.net_chan.client_rec', side_effect=RuntimeError('x')):
            self.assertEqual(ext_ui_port._remote_view(self.core, 'nobody'), (True, False))

    def test_not_found(self):
        from core.ui_port.clients import registry
        rec = registry(self.core).register('net', 'admin')
        got = self.queries.run_query(self.core, 'net', 'admin', 'ext.instance', {'name': 'dw9', 'since': 0},
                                     client=rec.id)
        self.assertEqual(got, {'found': False, 'state': None, 'log': []})

    def test_viewer_operator_refused(self):
        from core.ui_port.clients import registry
        for role in ('viewer', 'operator'):
            with self.subTest(role=role):
                rec = registry(self.core).register('net', role)
                with self.assertRaises(Exception):
                    self.queries.run_query(self.core, 'net', role, 'ext.instance', {'name': 'dw1'}, client=rec.id)


if __name__ == '__main__':
    unittest.main()
