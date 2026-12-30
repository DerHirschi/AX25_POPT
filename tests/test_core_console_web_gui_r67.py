"""
Gap audit R67 (GUI-2 > KOORDINATION): the remote GUI listener (web area 'gui', S3.1) without GUI:
'--web gui on|off [--web-port N] [--web-host HOST] [--web-tls CERT,KEY|off]' (core/console_web.py).
The same rule as the page 'Remote GUI' and the listener start (web.web_cfg.start_problem on the area as
cfg.web_cfg normalizes it): another address than this computer only with certificate and key (SECURITY>GUI-29 c),
never allow_plain or behind_proxy (GUI_FORCED), checked on every 'on'. Example values only (RFC 5737, 10093+n).
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_web as cw
from cfg.web_cfg import GUI_AREA, normalize_web_area_cfg, normalize_web_cfg
from tests.test_core_console_access import BLOCKER, MAIN, _run

SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
print('WEB ' + json.dumps(POPT_CFG._config.get('web', {})))
'''


class FakeCfg:
    """ a stored web section like POPT_CFG keeps it: 'gui' only once set """

    def __init__(self, gui=None):
        area = {'enabled': False, 'host': '127.0.0.1', 'tls_cert': '', 'tls_key': '', 'allow_plain': False,
                'behind_proxy': False, 'allowed_hosts': []}
        self.web = {'sys': dict(area, port=10082), 'bbs': dict(area, port=10081)}
        if gui is not None:
            self.web[GUI_AREA] = gui
        self.stored = []

    def set_web_listener(self, area, enabled=None, port=None):
        raise AssertionError('gui goes through set_web_cfg (set_web_listener knows sys and bbs only)')

    def set_web_cfg(self, web):
        self.stored.append(web)
        self.web = json.loads(json.dumps(web))

    def get_web_cfg(self):
        return normalize_web_cfg(json.loads(json.dumps(self.web)))

    def save_MAIN_CFG_to_file(self):
        pass

    def flush_saves(self, timeout):
        return True


class TestGuiArea(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cw, 'FileWatch', watch), mock.patch.object(cw, 'check_writable', return_value=''),
                  mock.patch.object(cw, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        self.cert = self._file('cert.pem')
        self.key = self._file('key.pem')

    def _file(self, name):
        path = os.path.join(self.tmp, name)
        with open(path, 'w') as f:
            f.write('-----BEGIN TEST-----\n')
        os.chmod(path, 0o600)
        return path

    def run_web(self, cfg, *args, login=True, **kw):
        return cw.run_web(cfg, *args, out=self.out.append, login_exists=lambda: login, in_use=lambda h, p: False,
                          **kw)

    def gui(self, cfg):
        return cfg.web[GUI_AREA]

    def test_on_local(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093), 0, self.out)
        gui = self.gui(cfg)
        self.assertEqual((gui['enabled'], gui['host'], gui['port']), (True, '127.0.0.1', 10093))
        self.assertEqual((gui['allow_plain'], gui['behind_proxy']), (False, False))
        fresh = FakeCfg().get_web_cfg()                                     # sys and bbs untouched
        self.assertEqual((cfg.web['sys'], cfg.web['bbs']), (fresh['sys'], fresh['bbs']))
        self.assertIn('Remote GUI on: 127.0.0.1:10093', self.out[-1])
        self.assertEqual(self.audit[0][0], ('gui', 'enabled'))
        self.assertEqual(self.audit[0][1]['port'], 10093)

    @unittest.skipUnless(os.name == 'posix', 'mode bits: POSIX only (the listener checks them there only)')
    def test_key_readable_by_others_refused(self):
        """ E11.04 (handbook: stored only if the listener could start so): the listener refuses a key that
            group/others may read - so does --web gui on, nothing stored; the BBS web only notes it """
        os.chmod(self.key, 0o644)
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093, tls=f'{self.cert},{self.key}'), 2)
        self.assertIn('readable for group/others', self.out[-1])
        self.assertIn('nothing changed', self.out[-1])
        self.assertEqual(cfg.stored, [])
        cfg.web[GUI_AREA] = dict(cfg.get_web_cfg().get(GUI_AREA) or {}, tls_cert=self.cert, tls_key=self.key)
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093), 2)      # the stored key: the same
        self.assertIn('readable for group/others', self.out[-1])
        self.assertEqual(self.run_web(cfg, 'gui', 'off'), 0)                    # off: stored as given
        os.chmod(self.key, 0o600)                                               # counter-check
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', port=10093, tls=f'{self.cert},{self.key}'), 0, self.out)
        bbs = FakeCfg()
        os.chmod(self.key, 0o644)
        self.assertEqual(self.run_web(bbs, 'bbs', 'on', host='0.0.0.0', tls=f'{self.cert},{self.key}'), 0)

    def test_other_host_without_tls_warns(self):
        """ N199: another host without TLS is stored (home network), with the clear text warning (SOLL A) """
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', host='0.0.0.0'), 0, self.out)
        self.assertEqual((self.gui(cfg)['enabled'], self.gui(cfg)['host']), (True, '0.0.0.0'))
        self.assertIn(cw.GUI_PLAIN, self.out)
        self.assertIsNot(self.audit[-1][1].get('tls'), True)      # tls only with --web-tls (as before)
        # counter check: with certificate and key it is stored without the warning
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', host='0.0.0.0', tls=f'{self.cert},{self.key}'), 0, self.out)
        gui = self.gui(cfg)
        self.assertEqual((gui['enabled'], gui['host'], gui['tls_cert'], gui['tls_key']),
                         (True, '0.0.0.0', self.cert, self.key))
        self.assertEqual(self.audit[-1][1].get('tls'), True)
        self.assertEqual(self.audit[-1][1].get('host'), '0.0.0.0')
        self.assertNotIn(cw.GUI_PLAIN, self.out)

    def test_page_rule_is_the_same(self):
        """ the page's needs_tls and start_problem of the area agree (one rule, SECURITY>GUI-29 c) """
        from gui.settings import remote_gui_model as rm
        from web.web_cfg import start_problem
        for host in ('127.0.0.1', '::1', 'localhost', '0.0.0.0', '192.0.2.10', '::'):
            for tls in ((), (self.cert, self.key)):
                form = {'enabled': True, 'host': host, 'tls_cert': tls[0] if tls else '',
                        'tls_key': tls[1] if tls else ''}
                area = normalize_web_area_cfg(GUI_AREA, dict(form))
                with self.subTest(host=host, tls=bool(tls)):
                    self.assertEqual(rm.needs_tls(form), bool(start_problem(GUI_AREA, area, proxy_support=True)))

    def test_stored_plain_outside_loopback_switched_on_with_the_warning(self):
        """ N199: a gui area outside loopback without TLS (e.g. from a config import) goes on with the warning;
        allow_plain and behind_proxy in the stored area stay False (GUI_FORCED) """
        cfg = FakeCfg(gui={'enabled': False, 'host': '198.51.100.7', 'port': 10094, 'allow_plain': True,
                           'behind_proxy': True})
        self.assertEqual(self.run_web(cfg, 'gui', 'on'), 0, self.out)
        self.assertIn(cw.GUI_PLAIN, self.out)
        gui = self.gui(cfg)
        self.assertEqual((gui['enabled'], gui['allow_plain'], gui['behind_proxy']), (True, False, False))
        # off is always possible
        self.assertEqual(self.run_web(cfg, 'gui', 'off'), 0, self.out)
        gui = self.gui(cfg)
        self.assertEqual((gui['enabled'], gui['allow_plain'], gui['behind_proxy']), (False, False, False))

    def test_off_with_host_outside_notes_tls(self):
        """ SECURITY>GUI-2-18 KANN 2: off with a host outside loopback is stored, with a note; counter check:
        off on loopback gives no note """
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'off', host='0.0.0.0'), 0, self.out)
        self.assertEqual(self.gui(cfg)['host'], '0.0.0.0')
        self.assertIn(cw.GUI_PLAIN, self.out)
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'gui', 'off', host='127.0.0.1'), 0, self.out)
        self.assertNotIn(cw.GUI_PLAIN, self.out)
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'gui', 'off', host='0.0.0.0', tls=f'{self.cert},{self.key}'), 0)
        self.assertNotIn(cw.GUI_PLAIN, self.out)

    def test_tls_off_back_to_local(self):
        cfg = FakeCfg(gui={'enabled': True, 'host': '0.0.0.0', 'port': 10094, 'tls_cert': self.cert,
                           'tls_key': self.key})
        self.assertEqual(self.run_web(cfg, 'gui', 'on', tls='off'), 0, self.out)     # N199: 0.0.0.0, the warning
        self.assertIn(cw.GUI_PLAIN, self.out)
        self.assertEqual((self.gui(cfg)['host'], self.gui(cfg)['tls_cert']), ('0.0.0.0', ''))
        self.assertEqual(self.run_web(cfg, 'gui', 'on', host='127.0.0.1', tls='off'), 0, self.out)
        gui = self.gui(cfg)
        self.assertEqual((gui['host'], gui['tls_cert'], gui['tls_key']), ('127.0.0.1', '', ''))

    def test_off_without_area_changes_nothing(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'off'), 0)
        self.assertEqual(cfg.stored, [])
        self.assertNotIn(GUI_AREA, cfg.web)
        self.assertIn('not set up', self.out[-1])
        self.assertEqual(self.audit, [])

    def test_other_keys_kept(self):
        cfg = FakeCfg(gui={'enabled': False, 'host': '127.0.0.1', 'port': 10095, 'max_gui': 5,
                           'allowed_hosts': ['192.0.2.20']})
        self.assertEqual(self.run_web(cfg, 'gui', 'on'), 0, self.out)
        gui = self.gui(cfg)
        self.assertEqual((gui['max_gui'], gui['allowed_hosts'], gui['port']), (5, ['192.0.2.20'], 10095))

    def test_login_note(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', login=False), 0)
        self.assertIn(cw.NO_GUI_LOGIN, self.out)
        self.assertNotIn(cw.NO_SYS_LOGIN, self.out)
        self.out.clear()
        self.assertEqual(self.run_web(cfg, 'gui', 'on', login=True), 0)
        self.assertNotIn(cw.NO_GUI_LOGIN, self.out)

    def test_bad_values(self):
        cfg = FakeCfg()
        for kw in ({'port': 0}, {'port': 70000}, {'host': 'popt.example'}, {'tls': 'only-one.pem'},
                   {'tls': f'{self.cert},{self.tmp}/missing.pem'}):
            with self.subTest(kw=kw):
                self.assertEqual(self.run_web(cfg, 'gui', 'on', **kw), 2)
        self.assertEqual(cfg.stored, [])

    def test_sys_and_bbs_unchanged(self):
        """ counter check: sys/bbs without host/tls still go through set_web_listener """
        cfg = FakeCfg()
        with mock.patch.object(FakeCfg, 'set_web_listener', return_value=True) as setter:
            self.assertEqual(self.run_web(cfg, 'bbs', 'on', port=10096), 0, self.out)
        setter.assert_called_once_with('bbs', enabled=True, port=10096)


class TestEndToEnd(unittest.TestCase):
    """ through PoPT.main in a fresh data folder (as the other console tools) """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def show(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('WEB ')][0]
        return json.loads(line[4:])

    def test_gui_on_off(self):
        before = self.show()
        res = _run(MAIN, self.dir, ['--web', 'gui', 'on', '--web-host', '0.0.0.0', '--web-port', '10097'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)                 # N199: no TLS, a warning
        self.assertIn('without TLS', res.stdout)
        self.assertEqual(self.show()[GUI_AREA]['host'], '0.0.0.0')
        res = _run(MAIN, self.dir, ['--web', 'gui', 'on', '--web-host', '127.0.0.1', '--web-port', '10097'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('Remote GUI on: 127.0.0.1:10097', res.stdout)
        after = self.show()
        self.assertEqual((after[GUI_AREA]['enabled'], after[GUI_AREA]['port']), (True, 10097))
        self.assertEqual({k: v for k, v in after.items() if k != GUI_AREA},
                         {k: v for k, v in before.items() if k != GUI_AREA})
        res = _run(MAIN, self.dir, ['--web', 'gui', 'off'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse(self.show()[GUI_AREA]['enabled'])

    def test_help_names_gui(self):
        res = _run(MAIN, self.dir, ['--help'])
        self.assertIn('sys|bbs|gui', res.stdout)


if __name__ == '__main__':
    unittest.main()
