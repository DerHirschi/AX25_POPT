"""
R72 (DEV-Plan-Wizard/berichte/LISTEN_ABGLEICH_R72.md D6): the setup check of the PRP console (PRIO 104) - on
without a call, without a shell key, with root allowed, with a limit out of range:
core/wizard/setup_check._check_prp_shell, its way through check_popt_cfg, the texts and the setup center (the
key pairs from prp.shell_state). Example calls MD<n>xxx only.
"""
import unittest
from unittest import mock

from core.wizard import setup_check as sc

OWN = {'MD1POP': {'stat_parm_cli': 'NODE'}}


def keys(findings):
    return [f.text_key for f in findings]


ON = dict(admin_shell=True, admin_shell_calls=['MD2OPR-1'])


class TestPrpShell(unittest.TestCase):

    def test_off_says_nothing(self):
        for cfg in (None, {}, dict(ON, admin_shell=False), dict(ON, admin_shell='yes'), 'x'):
            self.assertEqual(sc._check_prp_shell(cfg, []), [])

    def test_no_call(self):
        for calls in ([], ['all', '*'], None, 'MD2OPR'):
            out = sc._check_prp_shell(dict(ON, admin_shell_calls=calls), [])
            self.assertEqual(keys(out), ['wz_ck_shell_no_call'], calls)
            self.assertEqual((out[0].level, out[0].area), (sc.LEVEL_WARN, 'prp'))

    def test_no_key(self):
        out = sc._check_prp_shell(ON, [('MD1POP', 'MD3OPR')])
        self.assertEqual(keys(out), ['wz_ck_shell_no_key'])
        self.assertEqual(out[0].args, ('MD2OPR-1',))
        # the exact call with SSID counts (as prp.prp_shell.call_allowed)
        self.assertEqual(sc._check_prp_shell(ON, [('MD1POP', 'MD2OPR-1')]), [])
        self.assertEqual(keys(sc._check_prp_shell(ON, [('MD1POP', 'MD2OPR')])), ['wz_ck_shell_no_key'])

    def test_pairs_not_known(self):
        self.assertEqual(sc._check_prp_shell(ON, None), [])

    def test_many_calls_counted(self):
        calls = [f'MD{n}OPR' for n in range(1, 7)]
        out = sc._check_prp_shell(dict(ON, admin_shell_calls=calls), [])
        self.assertEqual(out[0].args, ('MD1OPR, MD2OPR, MD3OPR (+3)',))

    def test_root(self):
        out = sc._check_prp_shell(dict(ON, admin_shell_root_ok=True), [('MD1POP', 'MD2OPR-1')])
        self.assertEqual(keys(out), ['wz_ck_shell_root'])
        self.assertEqual(sc._check_prp_shell(dict(ON, admin_shell_root_ok=1), [('MD1POP', 'MD2OPR-1')]), [])

    def test_limits(self):
        from prp.prp_shell import LIMITS
        cfg = dict(ON, admin_shell_idle_min=5, admin_shell_rate_pct=90, admin_shell_out_kb=16,
                   admin_shell_session_h='x')
        out = sc._check_prp_shell(cfg, [('MD1POP', 'MD2OPR-1')])
        self.assertEqual(sorted(f.args for f in out),
                         [('admin_shell_idle_min', 5, LIMITS['admin_shell_idle_min'][1]),
                          ('admin_shell_rate_pct', 90, LIMITS['admin_shell_rate_pct'][2])])
        self.assertEqual({f.level for f in out}, {sc.LEVEL_INFO})


class _Cfg:

    def __init__(self, prp_cfg=None, ext=None, ports=None):
        self.prp_cfg = prp_cfg or {}
        self._ext = ext
        self._ports = ports or {}

    def get_ext_process_cfg(self):
        return self._ext

    def get_gpio_cfg(self):
        return {}

    def get_guiPARM_main_param_by_key(self, _key):
        return True

    def get_CFG_aprs_ais(self):
        return {}

    def get_CFG_aprs_igate(self):
        return {}

    def get_BBS_cfg(self):
        return {}

    def get_ft_cfg(self):
        return {}

    def get_CFG_by_key(self, _key):
        return {}

    def get_web_cfg(self):
        return None

    def get_mqtt_cfg(self):
        return None

    def get_stat_CFGs(self):
        return OWN

    def get_port_CFGs(self):
        return self._ports

    def get_Beacon_tasks(self):
        return []

    def get_guiCFG_locator(self):
        return 'JO31NA'


class TestWay(unittest.TestCase):

    def test_check_popt_cfg(self):
        out = keys(sc.check_popt_cfg(_Cfg(prp_cfg=dict(ON)), beacon_switch=True, shell_pairs=[]))
        self.assertIn('wz_ck_shell_no_key', out)
        out = keys(sc.check_popt_cfg(_Cfg(prp_cfg=dict(ON)), beacon_switch=True))
        self.assertNotIn('wz_ck_shell_no_key', out)      # pairs not known


class TestTexts(unittest.TestCase):

    def test_eleven_languages(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        sample = {'wz_ck_shell_no_call': (), 'wz_ck_shell_no_key': ('MD1ABC-1, MD2ABC-2, MD3ABC-3 (+2)',),
                  'wz_ck_shell_root': (), 'wz_ck_shell_limit': ('admin_shell_session_h', 9999, 24)}
        for key, args in sample.items():
            texts = STR_TABLE_WIZARD[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertEqual(text.count('{}'), len(args), (key, text))
                self.assertLessEqual(len(text.format(*args)), 120, (key, text))


class TestCenter(unittest.TestCase):

    def test_page(self):
        from gui.wizard import center_app
        finding = sc.Finding(sc.LEVEL_WARN, 'wz_ck_shell_no_call', (), sc.FIX_SETTINGS, 'prp')
        self.assertEqual(center_app.fix_target(finding), f'{sc.FIX_SETTINGS}:{center_app.SETTINGS_PAGES["prp"]}')

    def test_shell_pairs(self):
        from gui.wizard import center_app
        with mock.patch('gui.guiMain.ui_access.core_query') as query:
            self.assertIsNone(center_app.shell_pairs(object(), dict(ON, admin_shell=False)))
            query.assert_not_called()
            query.return_value = {'usable': True, 'pairs': [['MD1POP', 'MD2OPR-1'], ['x']], 'more': False}
            self.assertEqual(center_app.shell_pairs(object(), ON), [('MD1POP', 'MD2OPR-1')])
            query.assert_called_with(mock.ANY, 'prp.shell_state')
            query.return_value = {'usable': True, 'pairs': [], 'more': True}
            self.assertIsNone(center_app.shell_pairs(object(), ON))
            query.return_value = {'usable': False, 'pairs': []}
            self.assertIsNone(center_app.shell_pairs(object(), ON))
            query.side_effect = RuntimeError('refused')
            self.assertIsNone(center_app.shell_pairs(object(), ON))


if __name__ == '__main__':
    unittest.main()
