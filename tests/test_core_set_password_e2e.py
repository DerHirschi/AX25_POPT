"""
E10a (B-0304): --set-password end to end. Process 1 is the console tool (PoPT.py --set-password ...
--for prp --password-stdin) in an empty data directory. Process 2 is a fresh interpreter on the same
directory: it loads the UserDB from disk and runs the PRP login (challenge-response, OPT 23/24) between
a server and a client PRPAuthHandler that pass their frames to each other. The login with the password
from the console passes, a wrong one does not. Tkinter blocked in both processes.
Example values only: MD<n>xxx; the passwords are test values.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

PW = 'Test-Passwort-e2e-42'

BLOCKER = r'''
import sys
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
'''

MAIN = BLOCKER + r'''
import PoPT
sys.exit(PoPT.main(sys.argv[1:]))
'''

LOGIN = BLOCKER + r'''
import json
from types import SimpleNamespace
import cli  # noqa: F401  (import order)
from UserDB.UserDBmain import USER_DB
from UserDB.rights_manager import PRPRightsManager
from prp import prp_auth_handler
from prp.prp_auth_handler import PRPAuthHandler
from prp.prp_const import PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

prp_auth_handler.report_conn = lambda *a, **k: None       # no security engine in this process
RIGHTS = PRPRightsManager(SimpleNamespace(userDB=USER_DB))


class Core:
    """ one PoPT instance per side: nonces are per instance """


class Root:
    def __init__(self, uid, call, rights):
        self.uid, self.to_call_str, self.port_handler = uid, call, Core()
        self.own, self.remote, self.peer = {}, {}, None
        self.prp_state_manager = SimpleNamespace(set_own=self.own.__setitem__, get_own=self.own.get,
                                                 set_remote=self.remote.__setitem__, add_pending=lambda *a: None,
                                                 del_pending=lambda *a: None)
        self.prp_rights = rights

    def prp_tx(self, opt_id, tx_flag, data, prio=False):
        if opt_id == PRP_OPT_LOGIN_REQ:
            self.peer.handle_login_req(tx_flag, bytes(data))
        elif opt_id == PRP_OPT_LOGIN_RESP:
            self.peer.handle_login_resp(tx_flag, bytes(data))


def login(password):
    # server = the headless station MD2XYZ (password from its UserDB); client = the remote admin
    srv_root = Root('S', 'MD2XYZ', RIGHTS)
    cli_root = Root('C', 'MD2XYZ', SimpleNamespace(get_auth_password=lambda call: None, get_prp_secret=secret_of(lambda call: None)))
    server, client = PRPAuthHandler(srv_root), PRPAuthHandler(cli_root)
    srv_root.peer, cli_root.peer = client, server
    client.request_login(password)
    return bool(srv_root.own.get('login_ok')), bool(cli_root.remote.get('login_ok'))


stored = RIGHTS.get_prp_secret('MD2XYZ-7')        # N169: the PRP secret (H), not the SYS field
result = {'stored': bool(stored), 'good': login(sys.argv[1]), 'bad': login(sys.argv[1] + 'x')}
print('RESULT=' + json.dumps(result))
'''


def _env():
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL='CRITICAL')
    env.pop('DISPLAY', None)
    env.pop('POPT_NOGUI', None)
    return env


def _run(code, cwd, args=(), stdin_text='', timeout=120):
    return subprocess.run([sys.executable, '-c', code] + list(args), cwd=cwd, env=_env(),
                          capture_output=True, text=True, timeout=timeout, input=stdin_text)


class TestSetPasswordEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_console_password_opens_the_prp_login(self):
        res = _run(MAIN, self.dir, ['--nogui', '--set-password', 'MD2XYZ', '--for', 'prp', '--password-stdin'],
                   stdin_text=PW + '\n')
        out = res.stdout + res.stderr
        self.assertEqual(res.returncode, 0, out)
        self.assertNotIn(PW, out)                       # never echoed or logged
        login = _run(LOGIN, self.dir, [PW])
        out = login.stdout + login.stderr
        self.assertEqual(login.returncode, 0, out)
        self.assertNotIn('Traceback', out)
        line = [x for x in login.stdout.splitlines() if x.startswith('RESULT=')]
        self.assertEqual(len(line), 1, out)
        result = json.loads(line[0][len('RESULT='):])
        self.assertTrue(result['stored'])               # also found for an SSID of the call (base call)
        self.assertEqual(result['good'], [True, True])  # server login_ok, client got the ACK
        self.assertEqual(result['bad'], [False, False])

    def test_without_password_no_login(self):
        login = _run(LOGIN, self.dir, [PW])
        out = login.stdout + login.stderr
        self.assertEqual(login.returncode, 0, out)
        result = json.loads([x for x in login.stdout.splitlines() if x.startswith('RESULT=')][0][len('RESULT='):])
        self.assertFalse(result['stored'])
        self.assertEqual(result['good'], [False, False])


if __name__ == '__main__':
    unittest.main()
