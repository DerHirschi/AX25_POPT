"""
All 11 wizards end to end, headless (KOORDINATION, acceptance 22.12.): fresh config -> config -> running core
-> restart, with counter checks. The phases run in tests/tools/wizard_e2e_run.py, each in its own process, in one
temp folder that looks like an installation (program files linked, an own empty data/).

    A  first start wizard
    B  core without GUI, the other 10 wizards through their real menu functions (window stand-in, no Tk
       window); the running core has what they set; a cancelled wizard changes nothing; without the core
       a wizard says 'next start' (so the check 'no next start while the core runs' can fail)
    C  a new process reads the config
    D  core again: the result is there after a restart

Nothing transmits: all radio ticks stay off (checked: beacon, routing, forward connect off). The only
listener is a telnet port on 127.0.0.1. Example values only: calls MD..., addresses RFC 5737.
Linux only (symlinks); about 30-40 s.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = os.path.join(REPO, 'tests', 'tools', 'wizard_e2e_run.py')


def _install(tmp):
    for name in os.listdir(REPO):
        if name in ('data', 'tests') or name.startswith('.'):
            continue
        os.symlink(os.path.join(REPO, name), os.path.join(tmp, name))
    os.symlink(os.path.join(REPO, 'tests'), os.path.join(tmp, 'tests'))
    os.makedirs(os.path.join(tmp, 'data'))


def _free(kind, low=10093):
    for port in range(low, 49151):
        with socket.socket(socket.AF_INET, kind) as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('no free port')


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only (symlinked installation)')
class TestWizardsEndToEnd(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix='popt-wizard-e2e-')
        cls.tmp = cls._tmp.name
        _install(cls.tmp)
        axip = _free(socket.SOCK_DGRAM)
        tn = _free(socket.SOCK_STREAM, axip + 1)
        cls.tn_port = tn
        cls.out = {}
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        env.pop('DISPLAY', None)             # headless: no Tk window may be needed
        for phase in 'ABCD':
            res = subprocess.run([sys.executable, HELPER, phase, str(axip), str(tn)], cwd=cls.tmp, env=env,
                                 capture_output=True, text=True, timeout=180)
            line = [ln for ln in res.stdout.splitlines() if ln.startswith('RESULT ')]
            cls.out[phase] = json.loads(line[-1][7:]) if line else {
                'fail': [f'no result, rc={res.returncode}: {res.stderr[-2000:]}']}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_0_no_failures(self):
        for phase in 'ABCD':
            self.assertEqual(self.out[phase]['fail'], [], phase)

    def test_a_first_start(self):
        self.assertEqual(self.out['A']['first_start'], [[True, 'wz_res_station'], [True, 'wz_res_port']])

    def test_b_every_wizard_ok_and_live(self):
        wizards = self.out['B']['wizards']
        self.assertEqual(sorted(wizards), ['access', 'aprs', 'bbs', 'beacon', 'converse', 'fwd', 'netrom', 'node',
                                           'port', 'tnn'])
        for name, got in wizards.items():
            self.assertTrue(got['results'], name)
            for ok, key in got['results']:
                self.assertTrue(ok, (name, key))
                self.assertNotIn('next_start', key, (name, 'the running core was not used'))
        self.assertEqual(wizards['port']['polls'], [['wz_res_port_starting', [True, 'wz_res_port_running', [1]]]])
        for name in ('node', 'netrom', 'tnn'):
            self.assertEqual([p[1][:2] for p in wizards[name]['polls']], [[True, 'wz_res_nl_active']], name)

    def _core_ok(self, core):
        self.assertEqual(sorted(core['ports']), ['0', '1'])
        self.assertTrue(all(running for _typ, running in core['ports'].values()), core['ports'])
        self.assertEqual(core['ports']['1'][0], 'TelnetPort')
        self.assertTrue(core['telnet_listens'])
        self.assertEqual(core['access'], {'prp_set': True, 'tn_mode': 'off', 'tn_pw_set': False, 'level': 'admin'})
        self.assertEqual(core['beacons'], [['MD1ABC', 'BEACON', False]])          # radio rule: off
        self.assertEqual(core['aprs_loc'], 'JO31NF')
        self.assertEqual(core['bbs_user'], 'MD1ABC-8')
        self.assertEqual(core['bbs_partners'], ['MD2BBS'])
        self.assertTrue(core['fwd_no_connect'])                                   # radio rule: no connect
        self.assertEqual(core['routing_node'], 'MD1ABC-5')
        self.assertFalse(core['routing_enabled'])                                 # radio rule: off

    def test_b_running_core(self):
        self.assertTrue(self.out['B']['ports_up_at_start'])
        self.assertTrue(self.out['B']['bbs_settled'])
        self._core_ok(self.out['B']['core'])

    def test_b_converse_live(self):
        before, after = self.out['B']['conv_before'], self.out['B']['conv_after']
        self.assertEqual(after['cfg_hostname'], 'testhost')
        self.assertNotEqual(after['cfg_rate_lines'], before['cfg_rate_lines'])     # 'strict' changed it ...
        self.assertEqual(after['core_rate_lines'], after['cfg_rate_lines'])        # ... and the engine has it

    def test_b_counter_cancel_changes_nothing(self):
        self.assertEqual(self.out['B']['cancel'], {'finish': False, 'cfg_same': True, 'core_same': True})

    def test_b_counter_without_core_says_next_start(self):
        keys = [key for _ok, key in self.out['B']['offline_results']]
        self.assertIn('wz_res_cw_next_start', keys)

    def test_c_config(self):
        cfg = self.out['C']['cfg']
        self.assertEqual(cfg['stations'], ['MD1ABC', 'MD1ABC-5', 'MD1ABC-7', 'MD1ABC-8'])
        self.assertEqual(sorted(cfg['ports']), ['0', '1'])
        self.assertEqual(cfg['ports']['1'], ['TELNET', ['127.0.0.1', self.tn_port]])
        self.assertEqual(cfg['beacons'], [['MD1ABC', 'BEACON', False]])
        self.assertEqual(cfg['aprs_loc'], 'JO31NF')
        self.assertEqual(cfg['bbs_user'], 'MD1ABC-8')
        self.assertEqual(cfg['bbs_partners'], ['MD2BBS'])
        self.assertEqual(cfg['routing_node'], 'MD1ABC-5')
        self.assertFalse(cfg['routing_enabled'])
        self.assertEqual(cfg['routing_links'], ['MD1INP', 'MD3NOD'])
        self.assertEqual(cfg['access'], {'prp_set': True, 'tn_mode': 'off', 'tn_pw_set': False, 'level': 'admin'})

    def test_d_restart(self):
        self.assertTrue(self.out['D']['ports_up'])
        self.assertTrue(self.out['D']['bbs_settled'])
        self._core_ok(self.out['D']['core'])
        self.assertEqual(self.out['D']['core']['conv_rate_lines'], self.out['C']['cfg']['conv_rate_lines'])

    def test_no_secret_in_output(self):
        """ the made up password never shows in what the phases print """
        text = json.dumps(self.out)
        self.assertNotIn('E2e', text)


if __name__ == '__main__':
    unittest.main()
