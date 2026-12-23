import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G6b: monitor colours by category (PMS, PRP, NET/ROM, APRS) on top of the port colours."""
import json
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.mon_color_model import (MonitorColors, normalize, default_config, CATEGORIES, tag_name,
                                         DEFAULT_FG, CFG_KEY, check)
from gui.guiMain.frames import guiMain_MonFrame as mf
from gui.guiMain import mon_format


def frame(**kw):
    base = {'from_call_str': 'MD1TES', 'to_call_str': 'TEST01', 'ctl_flag': 'I', 'pid_hex': '0xf0'}
    base.update(kw)
    return base


def all_on(**fg):
    cfg = default_config()
    for cat in CATEGORIES:
        cfg[cat]['on'] = True
    return cfg


class TestModel(unittest.TestCase):
    def test_default_off_and_json(self):
        cfg = default_config()
        self.assertFalse(MonitorColors(cfg).active)
        self.assertEqual(json.loads(json.dumps(cfg)), cfg)
        self.assertIsNone(MonitorColors(cfg).category(frame(ctl_flag='UI', to_call_str='APRS')))

    def test_normalize_old_and_broken(self):
        self.assertEqual(normalize(None), default_config())
        self.assertEqual(normalize('x'), default_config())
        n = normalize({'aprs': {'on': 1, 'fg': 'red'}, 'netrom': {'on': True, 'fg': '#ABCDEF'}, 'xx': {}})
        self.assertTrue(n['aprs']['on'])
        self.assertEqual(n['aprs']['fg'], DEFAULT_FG['aprs'])     # not a #rrggbb colour
        self.assertEqual(n['netrom']['fg'], '#abcdef')
        self.assertNotIn('xx', n)

    def test_categories(self):
        c = MonitorColors(all_on(), pms_calls=('TEST01-5',))
        self.assertEqual(c.category(frame(to_call_str='TEST01-3')), 'pms')        # any SSID
        self.assertEqual(c.category(frame(from_call_str='MD2XYZ', to_call_str='MD3XYZ', prp_mon={})), 'prp')
        self.assertEqual(c.category(frame(to_call_str='MD3XYZ', pid_hex='0xcf')), 'netrom')
        self.assertEqual(c.category(frame(to_call_str='NODES', ctl_flag='UI', netrom_cfg={'x': 1})), 'netrom')
        self.assertEqual(c.category(frame(to_call_str='APZ123', ctl_flag='UI')), 'aprs')
        self.assertEqual(c.category(frame(to_call_str='BEACON-1', ctl_flag='UI')), 'aprs')
        self.assertIsNone(c.category(frame(to_call_str='APZ123', ctl_flag='I')))      # APRS only UI
        self.assertIsNone(c.category(frame(to_call_str='MD3XYZ')))

    def test_only_switched_on_categories(self):
        cfg = all_on()
        cfg['pms']['on'] = False
        c = MonitorColors(cfg, pms_calls=('TEST01',))
        self.assertIsNone(c.category(frame()))                                    # pms off, plain I frame
        self.assertEqual(c.category(frame(ctl_flag='UI', to_call_str='TEST01', pid_hex='0xcf')), 'netrom')

    def test_pms_on_the_station_base_call_keeps_tx_rx(self):
        """ KOORDINATION>GUI-2-43 (user, live 2.127.64): PMS MD1TES-8 on the base call of the station MD1TES;
        the own QSO MD1TES <-> MD2ABC in both directions was all PMS orange, TX/RX colours of the port lost """
        c = MonitorColors(all_on(), pms_calls=('MD1TES-8',), own_calls=('MD1TES', 'MD1TES-2'))
        for kw in (dict(from_call_str='MD1TES', to_call_str='MD2ABC'),
                   dict(from_call_str='MD2ABC', to_call_str='MD1TES-2'),
                   dict(from_call_str='MD2ABC-0', to_call_str='MD1TES-0', ctl_flag='SABM')):
            self.assertIsNone(c.category(frame(pid_hex='', **kw)), kw)     # no category span: TX/RX colour
        self.assertEqual(c.category(frame(from_call_str='MD2ABC', to_call_str='MD1TES-8')), 'pms')
        self.assertEqual(c.category(frame(from_call_str='MD1TES-8', to_call_str='MD2ABC')), 'pms')
        # the box on a call of its own: any SSID as before
        c = MonitorColors(all_on(), pms_calls=('MD3BOX-1',), own_calls=('MD1TES',))
        self.assertEqual(c.category(frame(to_call_str='MD3BOX-5')), 'pms')
        # PMS without SSID on the station base call: only the bare call, SSID 0
        c = MonitorColors(all_on(), pms_calls=('MD1TES',), own_calls=('MD1TES-1',))
        self.assertEqual(c.category(frame(from_call_str='MD2ABC', to_call_str='MD1TES', pid_hex='')), 'pms')
        self.assertIsNone(c.category(frame(from_call_str='MD2ABC', to_call_str='MD1TES-1', pid_hex='')))

    def test_nocall_is_no_pms(self):
        c = MonitorColors(all_on(), pms_calls=('NOCALL', ''))
        self.assertIsNone(c.category(frame(to_call_str='NOCALL')))


class TestCheck(unittest.TestCase):
    def test_check(self):
        self.assertEqual(check(default_config()), [])
        cfg = default_config()
        cfg['aprs']['fg'] = 'green'
        self.assertEqual(check(cfg), [('aprs', 'green')])


class TestSettingsTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        from gui.settings import guiMonColorSettings as tabmod
        self.store = {'gui_cfg_sound': True}
        cfg = tabmod.POPT_CFG
        self.patches = [
            mock.patch.object(cfg, 'load_guiPARM_main', side_effect=lambda: json.loads(json.dumps(self.store))),
            mock.patch.object(cfg, 'save_guiPARM_main', side_effect=lambda d: self.store.update(d)),
            mock.patch.object(cfg, 'get_BBS_cfg', return_value={'user': 'TEST01'}),
        ]
        for p in self.patches:
            p.start()
        self.gui = mock.Mock()
        nb = ttk.Notebook(self.root)
        self.tab = tabmod.MonColorSettings(nb, SimpleNamespace(get_root_gui=lambda: self.gui))

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.root.destroy()

    def test_defaults_and_no_change(self):
        self.assertEqual(normalize(self.tab.form()), default_config())
        self.assertFalse(self.tab.has_changes())
        self.assertFalse(self.tab.save_config())
        self.assertNotIn(CFG_KEY, self.store)

    def test_save(self):
        self.tab._on_vars['aprs'].set(True)
        self.tab._fg_vars['aprs'].set('#123ABC')
        self.assertTrue(self.tab.has_changes())
        self.assertTrue(self.tab.save_config())
        self.assertEqual(self.store[CFG_KEY]['aprs'], {'on': True, 'fg': '#123abc'})
        self.assertTrue(self.store['gui_cfg_sound'])                      # other keys kept
        self.gui.load_mon_colors.assert_called_once_with()
        self.assertFalse(self.tab.has_changes())

    def test_bad_colour_saves_nothing(self):
        self.tab._on_vars['netrom'].set(True)
        self.tab._fg_vars['netrom'].set('blau')
        self.assertFalse(self.tab.save_config())
        self.assertEqual(len(self.tab.errors), 1)
        self.assertIn('blau', self.tab.error_lines()[0])
        self.assertNotIn(CFG_KEY, self.store)
        self.gui.load_mon_colors.assert_not_called()


class TestMonitorTags(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.text = tk.Text(self.root)

    def tearDown(self):
        self.root.destroy()

    def fake(self, colors):
        var = lambda v: SimpleNamespace(get=lambda: v)
        return SimpleNamespace(mon_txt=self.text, _gui_root=SimpleNamespace(mon_colors=colors),
                               _mon_dec_dist_var=var(False), _mon_dec_aprs_var=var(False),
                               _mon_dec_nr_var=var(False), _mon_prp_dec_var=var('off'),
                               _mon_dec_hex_var=var(False), _setting_mon_encoding=var('Auto'),
                               _scroller=mock.Mock(at_end=lambda: True))

    def test_category_tag_on_frame_text(self):
        cfg = default_config()
        cfg['aprs']['on'] = True
        colors = MonitorColors(cfg)
        fake = self.fake(colors)
        mf.MonitorFrame.set_category_tags(fake)
        self.assertEqual(self.text.tag_cget(tag_name('aprs'), 'foreground'), DEFAULT_FG['aprs'])
        self.assertEqual(self.text.tag_cget(tag_name('pms'), 'foreground'), '')        # off: no colour
        batch = [dict(frame(to_call_str='APZ123', ctl_flag='UI'), port_conf={'parm_PortNr': 0}),
                 dict(frame(), port_conf={'parm_PortNr': 0})]
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=['aprs line\n', 'plain line\n']):
            mf.MonitorFrame.monitor_q_task(fake, batch)
        self.assertEqual([str(i) for i in self.text.tag_ranges(tag_name('aprs'))], ['1.0', '2.0'])

    def test_off_adds_no_tags(self):
        fake = self.fake(MonitorColors())
        mf.MonitorFrame.set_category_tags(fake)
        with mock.patch.object(mon_format, 'monitor_frame_inp', return_value='x\n'):
            mf.MonitorFrame.monitor_q_task(fake, [dict(frame(to_call_str='APZ123', ctl_flag='UI'),
                                                       port_conf={'parm_PortNr': 0})])
        for cat in CATEGORIES:
            self.assertEqual(self.text.tag_ranges(tag_name(cat)), ())

    def test_category_above_port_tag(self):
        self.text.tag_config('rx0', foreground='#111111')
        fake = self.fake(MonitorColors(all_on()))
        mf.MonitorFrame.set_category_tags(fake)
        order = list(self.text.tag_names())
        self.assertGreater(order.index(tag_name('aprs')), order.index('rx0'))
        self.assertEqual(order[-1], 'sel')


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab import STR_TABLE
        keys = ['cfg_monc_tab', 'cfg_monc_hint', 'cfg_monc_choose', 'cfg_monc_pms_call', 'cfg_monc_bad_color'] + \
               [f'cfg_monc_cat_{c}' for c in CATEGORIES]
        for key in keys:
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(STR_TABLE[key]), key)
        for row in (STR_TABLE['cfg_monc_bad_color'], STR_TABLE['cfg_monc_pms_call']):
            for txt in row:
                txt.format('a', 'b')


if __name__ == '__main__':
    unittest.main()
