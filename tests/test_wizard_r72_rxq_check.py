"""
R72 (DEV-Plan-Wizard/berichte/LISTEN_ABGLEICH_R72.md D4): the setup check of the receive quality - a Dire Wolf
instance PoPT starts for a port, without '-q d' (not read) or with '-q h' (no levels):
core/wizard/setup_check._check_rx_quality, its way through check_popt_cfg, the texts. Example calls MD<n>xxx only.
"""
import unittest

from core.wizard import setup_check as sc

OWN = {'MD1POP': {'stat_parm_cli': 'NODE'}}


def inst(name='dw0', **kw):
    out = dict(name=name, exe='direwolf', conf='direwolf.conf', tx_confirm=False, extra_args=[])
    out.update(kw)
    return out


def port(instance='dw0'):
    return {'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1POP'], 'parm_ext_instance': instance}


def keys(findings):
    return [f.text_key for f in findings]


class TestRxQuality(unittest.TestCase):

    def test_tx_confirm_reads(self):
        self.assertEqual(sc._check_rx_quality({0: port()}, [inst(tx_confirm=True)]), [])

    def test_no_quiet_decode(self):
        out = sc._check_rx_quality({3: port()}, [inst()])
        self.assertEqual(keys(out), ['wz_ck_rxq_not_read'])
        self.assertEqual((out[0].level, out[0].args, out[0].fix, out[0].area),
                         (sc.LEVEL_INFO, (3,), sc.FIX_SETTINGS, 'port'))

    def test_extra_args_decide(self):
        # '-d o' in the extra arguments brings '-q d' with it (direwolf_gen.build_argv), so does an own '-q d'
        self.assertEqual(sc._check_rx_quality({0: port()}, [inst(extra_args=['-d', 'o'])]), [])
        self.assertEqual(sc._check_rx_quality({0: port()}, [inst(extra_args=['-q', 'd'])]), [])
        self.assertEqual(sc._check_rx_quality({0: port()}, [inst(extra_args=['-qd'])]), [])

    def test_no_level(self):
        out = sc._check_rx_quality({1: port()}, [inst(tx_confirm=True, extra_args=['-q', 'h'])])
        self.assertEqual(keys(out), ['wz_ck_rxq_no_level'])
        self.assertEqual(out[0].args, (1,))
        # without '-q d' only the stronger finding
        self.assertEqual(keys(sc._check_rx_quality({1: port()}, [inst(extra_args=['-q', 'h'])])),
                         ['wz_ck_rxq_not_read'])

    def test_only_ports_with_an_own_instance(self):
        ports = {0: port(''), 1: port('foreign'), 2: {'parm_PortTyp': 'AXIP'}, 3: 'broken'}
        self.assertEqual(sc._check_rx_quality(ports, [inst()]), [])
        self.assertEqual(sc._check_rx_quality({0: port()}, None), [])
        self.assertEqual(sc._check_rx_quality({0: port()}, []), [])
        self.assertEqual(sc._check_rx_quality({0: port()}, ['x', {'name': ''}]), [])

    def test_one_finding_per_port(self):
        out = sc._check_rx_quality({0: port('dw0'), 1: port('dw1')},
                                   [inst('dw0'), inst('dw1', tx_confirm=True)])
        self.assertEqual([(f.text_key, f.args) for f in out], [('wz_ck_rxq_not_read', (0,))])

    def test_broken_instance_says_nothing(self):
        self.assertEqual(sc._check_rx_quality({0: port()}, [inst(extra_args=None)]), [])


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
        cfg = _Cfg(ext=[inst()], ports={0: port()})
        self.assertIn('wz_ck_rxq_not_read', keys(sc.check_popt_cfg(cfg, beacon_switch=True)))

    def test_check_popt_cfg_without_ext(self):
        class NoExt(_Cfg):
            def get_ext_process_cfg(self):
                raise AttributeError('no ext')
        out = keys(sc.check_popt_cfg(NoExt(ports={0: port()}), beacon_switch=True))
        self.assertNotIn('wz_ck_rxq_not_read', out)


class TestTexts(unittest.TestCase):

    def test_eleven_languages(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_ck_rxq_not_read', 'wz_ck_rxq_no_level'):
            texts = STR_TABLE_WIZARD[key]
            self.assertEqual(len(texts), 11, key)
            for text in texts:
                self.assertEqual(text.count('{}'), 1, (key, text))
                self.assertLessEqual(len(text.format(12)), 120, (key, text))


class TestCenter(unittest.TestCase):

    def test_page(self):
        from gui.wizard import center_app
        finding = sc.Finding(sc.LEVEL_INFO, 'wz_ck_rxq_not_read', (0,), sc.FIX_SETTINGS, 'port')
        self.assertEqual(center_app.fix_target(finding), f'{sc.FIX_SETTINGS}:{center_app.SETTINGS_PAGES["port"]}')


if __name__ == '__main__':
    unittest.main()
