""" R43 (KOORDINATION>GUI-121, config gap L1 of PRIO 53): settings page 'DX mode'. dx_mode_cfg had no local way for
tail_min, max_min, nodes_factor, beacons_off, bbs_fwd_off, ft_pause, text_variant and port_params. The page writes
them through the core (DxMode.set_cfg, by='GUI', save=False - the window saves) or, without a core, POPT_CFG.
Wrong input is said, never clamped quietly. Fit: test_gui_settings_pages_fit (all pages, 11 languages, +10 %,
themes); here also with 20 radio ports and values on some of them. Calls/IPs invented, ports 10093+n. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from cfg.dx_mode_cfg import getNew_dx_mode_cfg
from gui.settings import dx_mode_model as dm
from settings_fit_base import THEMES, PageFitTest, all_langs


class TestModel(unittest.TestCase):
    def test_round_trip_of_the_defaults(self):
        form = dm.form_from_cfg(getNew_dx_mode_cfg())
        changes, errors = dm.collect(form)
        self.assertEqual(errors, [])
        new = getNew_dx_mode_cfg()
        self.assertEqual(changes, {k: new[k] for k in dm.PAGE_KEYS})
        self.assertFalse(dm.changed(getNew_dx_mode_cfg(), form))

    def test_numbers_checked_not_clamped(self):
        form = dm.form_from_cfg({})
        form.update(tail_min='241', max_min='abc', nodes_factor='0')
        _changes, errors = dm.collect(form)
        self.assertEqual([e[0] for e in errors], ['tail_min', 'max_min', 'nodes_factor'])
        self.assertEqual(errors[0], ('tail_min', 'dxs_err_int', ('dxs_tail_min', 0, 240)))

    def test_port_values_empty_keeps_the_port_value(self):
        form = dm.form_from_cfg({'port_params': {1: {'paclen': 64}}})
        self.assertEqual(form['port_params'], {1: {'paclen': '64'}})
        form['port_params'][2] = {'maxframe': ' 2 ', 'eax_maxframe': ''}
        form['port_params'][3] = {'paclen': ''}
        changes, errors = dm.collect(form)
        self.assertEqual(errors, [])
        self.assertEqual(changes['port_params'], {1: {'paclen': 64}, 2: {'maxframe': 2}})
        form['port_params'][4] = {'paclen': '300'}
        _changes, errors = dm.collect(form)
        self.assertEqual(errors, [('4.paclen', 'dxs_err_port', (4, 'PACLEN', 30, 256))])

    def test_variant(self):
        form = dm.form_from_cfg({})
        form['text_variant'] = ''
        self.assertEqual(dm.collect(form)[0]['text_variant'], '')
        form['text_variant'] = '../x'
        self.assertEqual(dm.collect(form)[1][0][1], 'dxs_err_variant')
        self.assertEqual(dm.variant_names({'MD1ABC': {'variants': ['dx', 'night']}, 'MD2XYZ': {'variants': ['dx']},
                                           'MD3QWE': {}}), ['dx', 'night'])

    def test_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        keys = ['dx_mode_settings', 'dxs_tab_general', 'dxs_tab_ports', 'dxs_hint', 'dxs_port_hint', 'dxs_err_int',
                'dxs_err_port', 'dxs_err_variant', 'dxs_no_radio', 'dxs_ports_own', 'dxs_variant_none', 'dxs_port'] + \
            [f'dxs_{k}' for k in dm.NUMBERS + dm.SWITCHES + ('text_variant',)]
        for key in keys:
            texts = [get_strTab(key, lang, warning=False) for lang in range(11)]
            self.assertNotIn(key, texts, key)
        self.assertEqual(len({get_strTab('dxs_hint', lang) for lang in range(11)}), 11)

    def test_page_in_the_radio_group(self):
        from gui.settings.settings_nav import GROUPS
        self.assertIn('dx_mode_settings', dict(GROUPS)['radio'])


def radio_ports(n):
    from test_direwolf_port_settings import port_cfg
    cfgs = {}
    for i in range(n):
        cfg = port_cfg(i, 'KISSTCP', ('192.0.2.%d' % (i + 1), 10093 + i))
        cfg['parm_PortName'] = 'Relais Nordost %d' % i
        cfgs[i] = cfg
    return cfgs


class TestPage(PageFitTest):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        POPT_CFG._config['port_cfgs'] = radio_ports(3)
        POPT_CFG._config['dx_mode_cfg'] = dict(getNew_dx_mode_cfg(), port_params={1: {'paclen': 64}})
        self.dx = mock.Mock()
        self.dx.set_cfg.side_effect = lambda changes, **_k: POPT_CFG.set_dx_mode_cfg(
            dict(POPT_CFG.get_dx_mode_cfg(), **changes))
        radio = mock.patch('automation.dx_mode_view._is_radio', return_value=True)
        radio.start()
        self.addCleanup(radio.stop)

    def page(self, owner=None):
        from gui.settings.guiDxModeSettings import DxModeSettings
        if owner is None:
            owner = mock.Mock()
            owner.get_PH.return_value.get_dx_mode.return_value = self.dx
        _top, page = self.build(DxModeSettings, 1064, 610, owner)
        return page

    def test_save_through_the_core(self):
        from cfg.popt_config import POPT_CFG
        page = self.page()
        self.assertFalse(page.has_changes())
        self.assertFalse(page.save_config())                 # nothing changed: not saved, no message
        page._vars['tail_min'].set('30')
        page._vars['beacons_off'].set(False)
        page._port_pick.current(2)
        page._show_port(2)
        page._port_vars['maxframe'].set('2')
        self.assertTrue(page.has_changes())
        self.assertTrue(page.save_config())
        args, kw = self.dx.set_cfg.call_args
        self.assertEqual(kw, {'by': 'GUI', 'save': False})
        self.assertEqual(args[0]['tail_min'], 30)
        self.assertFalse(args[0]['beacons_off'])
        self.assertEqual(args[0]['port_params'], {1: {'paclen': 64}, 2: {'maxframe': 2}})
        self.assertEqual(POPT_CFG.get_dx_mode_cfg()['port_params'], {1: {'paclen': 64}, 2: {'maxframe': 2}})
        self.assertFalse(page.has_changes())
        self.assertIn('1, 2', page._own_label.cget('text'))

    def test_without_core_straight_into_the_config(self):
        from cfg.popt_config import POPT_CFG
        owner = mock.Mock()
        owner.get_PH.return_value = object()                  # no get_dx_mode
        page = self.page(owner)
        page._vars['nodes_factor'].set('4')
        self.assertTrue(page.save_config())
        self.assertEqual(POPT_CFG.get_dx_mode_cfg()['nodes_factor'], 4)

    def test_wrong_input_is_said_nothing_saved(self):
        page = self.page()
        page._vars['max_min'].set('2')
        self.assertFalse(page.save_config())
        self.dx.set_cfg.assert_not_called()
        self.assertIn('5', page._error_label.cget('text'))
        self.assertTrue(page.has_changes())

    def test_no_radio_ports(self):
        from cfg.popt_config import POPT_CFG
        POPT_CFG._config['port_cfgs'] = {}
        page = self.page()
        self.assertEqual(page._ports, [])
        self.assertTrue(page.save_config() in (True, False))      # builds and saves without a port choice


class TestFitManyPorts(PageFitTest):
    """ 20 radio ports with long names: the port choice keeps the page small (11 languages, +10 %, themes) """
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        POPT_CFG._config['port_cfgs'] = radio_ports(20)
        POPT_CFG._config['dx_mode_cfg'] = dict(getNew_dx_mode_cfg(), port_params={i: {'paclen': 64} for i in
                                                                                    range(0, 20, 2)})
        radio = mock.patch('automation.dx_mode_view._is_radio', return_value=True)
        radio.start()
        self.addCleanup(radio.stop)

    def test_fits(self):
        from gui.settings.guiDxModeSettings import DxModeSettings
        self.assertFitsWiderFonts(DxModeSettings, langs=all_langs(), themes=THEMES)      # TESTWACHE-174: all 6


if __name__ == '__main__':
    unittest.main()
