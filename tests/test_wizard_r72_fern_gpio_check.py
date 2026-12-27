"""
R72 PRIO 106 (DEV-Plan-Wizard/berichte/SKIZZE_FERN_GPIO.md §7): the setup check of remote GPIO.

core/wizard/setup_check._check_remote_gpio and its way through check_setup / check_popt_cfg; the texts; the setup
center (the pages of the fix button, the key pairs from prp.ui_keys). Example calls MD<n>xxx only.
"""
import unittest
from unittest import mock

from core.wizard import setup_check as sc

ON = dict(ui_enabled=True, ui_gpio_enabled=True)
OWN = {'MD1POP': {'stat_parm_cli': 'NODE'}}
PORTS = {0: {'parm_PortTyp': 'AXIP', 'parm_StationCalls': ['MD1POP']}}


def pin(bcm, **kw):
    conf = dict(pin=bcm, pin_dir_in=False, value=False)
    conf.update(kw)
    return conf


def keys(findings):
    return [f.text_key for f in findings]


class TestRules(unittest.TestCase):

    def test_off_says_nothing(self):
        for prp in (None, {}, dict(ON, ui_gpio_enabled=False), dict(ON, ui_gpio_enabled='yes'), 'x'):
            self.assertEqual(sc._check_remote_gpio(prp, {'pin_17': pin(17, remote_read=True, remote_set=True,
                                                                         remote_max_s=0)}, [], lambda c: False), [])

    def test_prp_over_ui_off(self):
        out = sc._check_remote_gpio(dict(ON, ui_enabled=False), {}, None)
        self.assertEqual(keys(out), ['wz_ck_rgpio_ui_off'])
        self.assertEqual((out[0].level, out[0].fix, out[0].area), (sc.LEVEL_WARN, sc.FIX_SETTINGS, 'prp'))

    def test_no_key(self):
        out = sc._check_remote_gpio(ON, {}, [])
        self.assertEqual(keys(out), ['wz_ck_rgpio_no_key'])
        self.assertEqual((out[0].level, out[0].area), (sc.LEVEL_WARN, 'prp'))

    def test_pairs_not_known_says_nothing(self):
        self.assertEqual(sc._check_remote_gpio(ON, {}, None, lambda c: False), [])

    def test_no_peer_with_read_right(self):
        pairs = [('MD1POP', 'MD2OPR'), ('MD1POP', 'MD3OPR-2')]
        asked = []

        def has_read(call):
            asked.append(call)
            return False
        out = sc._check_remote_gpio(ON, {}, pairs, has_read, own_calls={'MD1POP'})
        self.assertEqual(keys(out), ['wz_ck_rgpio_no_right'])
        self.assertEqual(out[0].area, 'gpio')
        self.assertEqual(sorted(asked), ['MD2OPR', 'MD3OPR-2'])      # never the own call

    def test_one_peer_with_right_is_fine(self):
        pairs = [('MD1POP', 'MD2OPR'), ('MD1POP', 'MD3OPR')]
        self.assertEqual(sc._check_remote_gpio(ON, {}, pairs, lambda c: c == 'MD3OPR', {'MD1POP'}), [])

    def test_right_not_known_says_nothing(self):
        pairs = [('MD1POP', 'MD2OPR'), ('MD1POP', 'MD3OPR')]
        self.assertEqual(sc._check_remote_gpio(ON, {}, pairs, lambda c: None if c == 'MD2OPR' else False,
                                               {'MD1POP'}), [])

        def broken(_call):
            raise RuntimeError('no db')
        self.assertEqual(sc._check_remote_gpio(ON, {}, pairs, broken, {'MD1POP'}), [])
        self.assertEqual(sc._check_remote_gpio(ON, {}, pairs, None, {'MD1POP'}), [])

    def test_unlimited_pins(self):
        gpio = {'pin_17': pin(17, remote_read=True, remote_set=True, remote_max_s=0),
                'pin_27': pin(27, remote_read=True, remote_set=True, remote_max_s=600),
                'pin_22': pin(22, remote_read=True, remote_set=False, remote_max_s=0),
                'pin_5': pin('5', remote_read=True, remote_set=True, remote_max_s=0),
                'remote_sensors': {'bme280': True}}
        out = sc._check_remote_gpio(ON, gpio, None)
        self.assertEqual(keys(out), ['wz_ck_rgpio_unlimited'])
        self.assertEqual((out[0].level, out[0].area, out[0].args), (sc.LEVEL_INFO, 'gpio', ('5, 17',)))

    def test_unlimited_fail_closed(self):
        """ only exactly True releases, only an int 0 is 'no limit' (as poptGPIO.remote_gpio.remote_pin_cfg) """
        gpio = {'a': pin(17, remote_read='yes', remote_set=True, remote_max_s=0),
                'b': pin(18, remote_read=True, remote_set=1, remote_max_s=0),
                'c': pin(19, remote_read=True, remote_set=True, remote_max_s='0'),
                'd': pin(20, remote_read=True, remote_set=True, remote_max_s=False),
                'e': pin('x', remote_read=True, remote_set=True, remote_max_s=0),
                'f': 'broken'}
        self.assertEqual(sc._check_remote_gpio(ON, gpio, None), [])
        self.assertEqual(sc._check_remote_gpio(ON, 'broken', None), [])

    def test_unlimited_many_pins_counted(self):
        gpio = {f'p{n}': pin(n, remote_read=True, remote_set=True, remote_max_s=0) for n in (5, 6, 12, 13, 16, 26)}
        out = sc._check_remote_gpio(ON, gpio, None)
        self.assertEqual(out[0].args, ('5, 6, 12, 13 (+2)',))

    def test_all_together(self):
        gpio = {'pin_17': pin(17, remote_read=True, remote_set=True, remote_max_s=0)}
        out = sc._check_remote_gpio(dict(ON, ui_enabled=False), gpio, [])
        self.assertEqual(keys(out), ['wz_ck_rgpio_ui_off', 'wz_ck_rgpio_no_key', 'wz_ck_rgpio_unlimited'])


class _Cfg:
    """ the getters check_popt_cfg reads """

    def __init__(self, prp_cfg, gpio_cfg):
        self.prp_cfg = prp_cfg
        self._gpio = gpio_cfg
        self.gpio_asked = 0

    def get_gpio_cfg(self):
        self.gpio_asked += 1
        return self._gpio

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
        return PORTS

    def get_Beacon_tasks(self):
        return []

    def get_guiCFG_locator(self):
        return 'JO31NA'


class TestWay(unittest.TestCase):

    def test_check_setup_passes_the_own_calls(self):
        out = sc.check_setup(OWN, PORTS, [], 'JO31NA', prp_cfg=ON, gpio_cfg={},
                             gpio_pairs=[('MD1POP', 'MD2OPR')], gpio_has_read=lambda c: False)
        self.assertIn('wz_ck_rgpio_no_right', keys(out))

    def test_check_popt_cfg(self):
        gpio = {'pin_17': pin(17, remote_read=True, remote_set=True, remote_max_s=0)}
        cfg = _Cfg(ON, gpio)
        out = keys(sc.check_popt_cfg(cfg, beacon_switch=True, gpio_pairs=[]))
        self.assertIn('wz_ck_rgpio_no_key', out)
        self.assertIn('wz_ck_rgpio_unlimited', out)
        # off: the GPIO config is not even read, nothing said
        cfg = _Cfg(dict(ON, ui_gpio_enabled=False), gpio)
        self.assertFalse([k for k in keys(sc.check_popt_cfg(cfg, beacon_switch=True, gpio_pairs=[]))
                          if k.startswith('wz_ck_rgpio')])
        self.assertEqual(cfg.gpio_asked, 0)

    def test_check_popt_cfg_without_prp(self):
        class NoPrp(_Cfg):
            @property
            def prp_cfg(self):
                raise KeyError('prp_cfg')

            @prp_cfg.setter
            def prp_cfg(self, _value):
                pass
        cfg = NoPrp(ON, {})
        self.assertFalse([k for k in keys(sc.check_popt_cfg(cfg, beacon_switch=True, gpio_pairs=[]))
                          if k.startswith('wz_ck_rgpio')])


class TestTexts(unittest.TestCase):

    def test_eleven_languages_short_one_placeholder(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_ck_rgpio_ui_off', 'wz_ck_rgpio_no_key', 'wz_ck_rgpio_no_right', 'wz_ck_rgpio_unlimited'):
            texts = STR_TABLE_WIZARD[key]
            self.assertEqual(len(texts), 11, key)
            want = 1 if key == 'wz_ck_rgpio_unlimited' else 0
            for text in texts:
                self.assertLessEqual(len(text.format('5, 6, 12, 13 (+2)')), 120, (key, text))
                self.assertEqual(text.count('{}'), want, (key, text))


class TestCenter(unittest.TestCase):

    def test_fix_pages_exist(self):
        from gui import gui_modules
        from gui.wizard import center_app
        for area in ('gpio', 'prp'):
            page = center_app.SETTINGS_PAGES[area]
            self.assertIn(page, gui_modules.OWNER['page'], area)
            finding = sc.Finding(sc.LEVEL_WARN, 'x', (), sc.FIX_SETTINGS, area)
            self.assertEqual(center_app.fix_target(finding), f'{sc.FIX_SETTINGS}:{page}')

    def test_gpio_pairs(self):
        from gui.wizard import center_app
        with mock.patch('gui.guiMain.ui_access.core_query') as query:
            self.assertIsNone(center_app.gpio_pairs(object(), dict(ON, ui_gpio_enabled=False)))
            query.assert_not_called()
            query.return_value = {'usable': True, 'pairs': [['MD1POP', 'MD2OPR'], ['bad']], 'more': False}
            self.assertEqual(center_app.gpio_pairs(object(), ON), [('MD1POP', 'MD2OPR')])
            query.assert_called_with(mock.ANY, 'prp.ui_keys')
            query.return_value = {'usable': False, 'pairs': []}
            self.assertIsNone(center_app.gpio_pairs(object(), ON))
            query.return_value = None
            self.assertIsNone(center_app.gpio_pairs(object(), ON))
            query.side_effect = RuntimeError('refused')
            self.assertIsNone(center_app.gpio_pairs(object(), ON))


    def test_gpio_has_read(self):
        """ #5 (LISTEN_ABGLEICH_R72): rule 1 in the center - rights.function_right(call, name='gpio_read') """
        from gui.wizard import center_app
        has_read = center_app.gpio_has_read(object())
        with mock.patch('gui.guiMain.ui_access.core_query') as query:
            query.return_value = False
            self.assertIs(has_read('MD2OPR'), False)
            query.assert_called_with(mock.ANY, 'rights.function_right', call='MD2OPR', name='gpio_read')
            query.return_value = True
            self.assertIs(has_read('MD2OPR'), True)
            for answer in (None, 'yes', 1, {}):
                query.return_value = answer
                self.assertIsNone(has_read('MD2OPR'), answer)
            query.side_effect = RuntimeError('refused')
            self.assertIsNone(has_read('MD2OPR'))

    def test_rule_1_through_the_center(self):
        """ the center's has_read in check_setup: no peer with the right -> wz_ck_rgpio_no_right """
        from gui.wizard import center_app
        with mock.patch('gui.guiMain.ui_access.core_query', return_value=False):
            out = sc.check_setup(OWN, PORTS, [], 'JO31NA', prp_cfg=ON, gpio_cfg={},
                                 gpio_pairs=[('MD1POP', 'MD2OPR')], gpio_has_read=center_app.gpio_has_read(object()))
        self.assertIn('wz_ck_rgpio_no_right', keys(out))

    def test_query_known_to_the_core(self):
        """ the name and arguments the center sends are those of the facade (UserDB/rights_ui_port.py) """
        import UserDB.rights_ui_port  # noqa: F401 - registers its queries
        from core.rights.registry import FUNCTION_RIGHTS
        from core.ui_port.queries import QUERIES
        if 'rights.function_right' not in QUERIES:
            self.skipTest('rights.function_right not in this tree (DEV-Rechte b4788e7e1)')
        q = QUERIES['rights.function_right']
        self.assertEqual(sorted(getattr(q, 'args', {}) or {}), ['call', 'name'])
        self.assertIn('gpio_read', FUNCTION_RIGHTS)


if __name__ == '__main__':
    unittest.main()
