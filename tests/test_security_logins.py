import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest
from types import SimpleNamespace

from cli.cli_main.BaycomLoginServer import BaycomLoginServer
from core.security import conn_ip, install, report_conn, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine
from prp.prp_auth_handler import PRPAuthHandler
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

IP = '198.51.100.9'


def axip_conn(via=()):
    return SimpleNamespace(axip_add=(IP, 10093), via_calls=list(via), port_id=3, to_call_str='MD2XYZ-1')


class LoginEnv(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_login_')
        cfg = getNew_security_cfg()
        cfg['rules']['login_fail']['mode'] = 'ban'
        self.eng = SecurityEngine(cfg, self.dir)
        self.eng.protect.replace([])
        install(SecurityAPI(self.eng, SecurityAdmin(self.eng)))

    def tearDown(self):
        uninstall()
        shutil.rmtree(self.dir, ignore_errors=True)

    def kinds(self):
        self.eng.pump()
        return [(e['service'], e['kind'], e['ip'], e.get('detail', {}).get('call')) for e in self.eng._events]


class TestConnIp(LoginEnv):
    def test_direct_axip_only(self):
        self.assertEqual(conn_ip(axip_conn()), IP)
        self.assertEqual(conn_ip(axip_conn(via=['DIGI1'])), '')          # never blame a digipeater
        self.assertEqual(conn_ip(SimpleNamespace(axip_add=('', 0))), '')   # radio port
        self.assertEqual(conn_ip(object()), '')                            # NET/ROM L4 circuit
        report_conn(axip_conn(via=['DIGI1']), 'sys_login', 'login_fail')
        self.assertEqual(self.kinds(), [('sys_login', 'login_fail', '', 'MD2XYZ-1')])


class TestBaycomLogin(LoginEnv):
    def setUp(self):
        super().setUp()
        from cli.cli_main import BaycomLoginServer as mod
        mod._FAIL_SERIES.clear()            # module level: counts over all connections

    def server(self):
        srv = BaycomLoginServer.__new__(BaycomLoginServer)
        srv._connection = axip_conn()
        srv._my_call_str, srv._to_call_str = 'MD1TES', 'MD2XYZ-1'
        srv._attempt_count, srv._is_auth, srv._fails = 0, False, 0
        srv._password, srv._positions = 'k3x9q', [1, 2, 3, 4, 5]
        return srv

    def test_s12_fake_answers_stay_silent(self):
        """ Baycom fake answers hide the real login string: no report, no f2b line, no warning (S12). """
        self.eng.f2b.set_enabled(True)
        f2b_lines = []
        self.eng.f2b.fail = lambda *args, **kwargs: f2b_lines.append(args)
        srv = self.server()
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            for _ in range(8):
                srv._text_input = 'wrong'
                srv._check_response()
        self.assertFalse([line for line in logs.output if not line.startswith('DEBUG')], logs.output)
        self.assertFalse(any('wrong' in line for line in logs.output))        # answer never logged
        self.assertEqual(self.kinds(), [])
        self.assertEqual(f2b_lines, [])
        self.assertFalse(self.eng.bans.is_banned(IP))
        self.eng.f2b.set_enabled(False)

    def test_ok_after_fakes_is_reported(self):
        srv = self.server()
        for _ in range(4):
            srv._text_input = 'wrong'
            srv._check_response()
        srv._positions = [1, 2, 3, 4, 5]           # a new SYS challenge (one answer per challenge)
        srv._text_input = 'xxk3x9qyy'
        with self.assertLogs('PoPT', level='INFO'):
            srv._check_response()
        self.assertEqual(self.kinds(), [('sys_login', 'login_ok', IP, 'MD2XYZ-1')])
        self.assertFalse(self.eng.bans.is_banned(IP))

    def fakes(self, srv, n):
        for _ in range(n):
            srv._text_input = 'wrong'
            srv._check_response()

    def test_r3_series_above_20_is_reported_once(self):
        """ More than 20 failed answers in a row: one WARNING line (no answers) and one
            login_fail_series event; 20 stay silent (user decision 2026-12-19, round 3). """
        srv = self.server()
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            self.fakes(srv, 20)
        self.assertFalse([line for line in logs.output if not line.startswith('DEBUG')])
        self.assertEqual(self.kinds(), [])
        srv2 = self.server()                       # a reconnect does not reset the series
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.fakes(srv2, 15)
        self.assertEqual(len(logs.output), 1, logs.output)
        self.assertIn('more than 20 failed SYS answers in a row', logs.output[0])
        self.assertFalse(any('wrong' in line for line in logs.output))
        self.eng.pump()
        self.assertEqual([(e['service'], e['kind'], e['ip'], e['detail'].get('count')) for e in self.eng._events],
                         [('sys_login', 'login_fail_series', IP, 21)])
        self.assertEqual([a['rule'] for a in self.eng._alerts], ['login_fail_series'])
        self.assertFalse(self.eng.bans.is_banned(IP))          # default mode warn

    def test_r3_login_ok_resets_series(self):
        from cli.cli_main import BaycomLoginServer as mod
        srv = self.server()
        self.fakes(srv, 20)
        mod._FAIL_SERIES[mod._base_call(srv._to_call_str)][2] = 0.0   # the SYS brake (R40 MUSS-1) is over
        srv._positions = [1, 2, 3, 4, 5]           # a new SYS challenge (one answer per challenge)
        srv._text_input = 'xxk3x9qyy'
        srv._check_response()
        srv = self.server()
        self.fakes(srv, 20)
        self.assertEqual([k for _s, k, _i, _c in self.kinds()], ['login_ok'])

    def test_r3_series_per_call(self):
        srv = self.server()
        self.fakes(srv, 15)
        other = self.server()
        other._to_call_str = 'MD3ABC'
        self.fakes(other, 15)
        self.assertEqual(self.kinds(), [])


class TestPrpLogin(LoginEnv):
    class Root:
        uid = 'U'
        to_call_str = 'MD2XYZ-1'

        def __init__(self, pw):
            self.prp_state_manager = SimpleNamespace(set_own=lambda k, v: None, set_remote=lambda k, v: None,
                                                     add_pending=lambda *a: None)
            self.prp_rights = SimpleNamespace(get_auth_password=lambda c: pw, get_prp_secret=secret_of(lambda c: pw))
            self.connection = axip_conn()
            self.tx = []

        def prp_tx(self, opt_id, tx_flag, data, prio=False):
            self.tx.append((opt_id, tx_flag, bytes(data)))

    def login(self, client_pw, server_pw='geheim'):
        c, s = self.Root(client_pw), self.Root(server_pw)
        ca, sa = PRPAuthHandler(c), PRPAuthHandler(s)
        ca.request_login(client_pw)
        sa.handle_login_req(True, b'')
        ca.handle_login_req(False, s.tx[-1][2])
        sa.handle_login_resp(True, c.tx[-1][2])

    def test_fail_and_ok(self):
        self.login('falsch')
        self.login('geheim')
        self.login('geheim', server_pw='')
        self.assertEqual([k[:3] for k in self.kinds()], [('prp', 'login_fail', IP), ('prp', 'login_ok', IP),
                                                         ('prp', 'login_fail', IP)])


if __name__ == '__main__':
    unittest.main()
