import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""NETROM-107 (R48, KOORDINATION>GUI-2): several node programs behind one AXIP address in the routing window.

* Links: a locked link shows 'locked: <reason>, next check hh:mm' (state column 'locked'), a warned one the sysop
  hint; the button 'Release' is only active for a locked link, asks first and posts the engine action
  'axip_unlock' (call, port); 'No' posts nothing.
* Configuration › AXIP address: the switches and numbers of routing['axip_share'], filled from and collected into
  the draft, numbers clamped to AXIP_SHARE_LIMITS; tooltips from param_doc (its gui path names the tab).
* Texts in all eleven languages with the placeholders of German; the link bar and the new tab fit 1280x720 and
  1536x810, also with 10 % wider fonts (no scroll bar, user 22.12.).
Counter-checks: an unlocked link keeps the button disabled; an unknown reason is shown as it comes.
"""
import os
import re
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from cfg.string_tab_routing import STR_TABLE_ROUTING as T
from core.routing.config import AXIP_SHARE_LIMITS, getNew_axip_share_cfg, getNew_link_cfg, link_type_id
from core.routing.constants import CODE_TYPES
from core.routing.routing_db import Peer
from gui.routing import share_model as sm
from tests.display_ok import display_ok

KEYS = ['rt_cfg_axip_share', 'rt_btn_share_unlock', 'rt_done_share_unlock', 'rt_state_share_locked'] + \
       sorted(k for k in T if k.startswith('rt_share_'))
LANG_LINKS = 'gui.routing.tab_links.POPT_CFG.get_guiCFG_language'
LANG_CFG = 'gui.routing.tab_config.POPT_CFG.get_guiCFG_language'
SIZES = ((1280, 720), (1536, 810))


def s_de(key):
    return T[key][0]


def _peer(share=None, call='MD1ABC', port_id=1):
    peer = Peer(dict(getNew_link_cfg(), call=call, port_id=port_id, typ=link_type_id('N'), enabled=True))
    peer.typ = CODE_TYPES['N']
    peer.link_state = 'down'
    if share is not None:
        peer.share = share
    return peer.snapshot()


def _locked(next_check):
    return dict(share_state='locked', share_reason='3 anomalies (cross_down, l3rtt_timeout)',
                share_calls=['MD1ABC', 'MD2ABC'], share_next_check=next_check, share_hint='x')


def _snap(*peers):
    return {'parts': {'status', 'peers', 'nodes', 'auto', 'locks'},
            'status': {'enabled': True, 'node_call': 'MD1TES', 'alias': 'TEST'},
            'peers': list(peers), 'nodes': [], 'auto': {}, 'locks': {}}


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_placeholders(self):
        self.assertGreater(len(KEYS), 20)
        for key in KEYS:
            with self.subTest(key=key):
                texts = T[key]
                self.assertEqual(len(texts), len(LANG_IND))
                want = sorted(re.findall(r'{(\w*)}', texts[0]))
                for lang, text in enumerate(texts):
                    self.assertTrue(text.strip(), (key, lang))
                    self.assertEqual(sorted(re.findall(r'{(\w*)}', text)), want, (key, lang))

    def test_doc_path_names_the_tab(self):
        from core.routing import param_doc
        for key in list(sm.SWITCHES) + list(sm.VALUES) + ['allow']:
            doc = param_doc.DOC[sm.doc_key(key)]
            self.assertEqual(doc.gui[0], f"{T['rt_area_config'][0]} › {T['rt_cfg_axip_share'][0]}")
            self.assertEqual(doc.gui[1], f"{T['rt_area_config'][1]} › {T['rt_cfg_axip_share'][1]}")


class TestModel(unittest.TestCase):
    def test_reason_in_gui_language(self):
        text = sm.reason_text('3 anomalies (cross_down, l3rtt_timeout)', s_de)
        self.assertEqual(text, '3 Auffälligkeiten (Abbrüche über Kreuz, L3RTT-Timeout)')
        self.assertEqual(sm.reason_text('same AXIP address', s_de), 'gleiche AXIP-Adresse')
        self.assertEqual(sm.reason_text('1 anomaly (new_kind)', s_de), '1 Auffälligkeiten (new_kind)')
        self.assertEqual(sm.reason_text('something else', s_de), 'something else')      # counter-check
        self.assertEqual(sm.reason_text('', s_de), '')

    def test_state_line(self):
        now = time.mktime((2026, 12, 23, 20, 0, 0, 0, 0, -1))
        line = sm.state_line(_locked(now + 600), s_de, now)
        self.assertEqual(line, 'gesperrt: 3 Auffälligkeiten (Abbrüche über Kreuz, L3RTT-Timeout), '
                               'nächste Prüfung 20:10')
        self.assertEqual(sm.state_line(_locked(0), s_de, now),
                         'gesperrt: 3 Auffälligkeiten (Abbrüche über Kreuz, L3RTT-Timeout)')
        self.assertIn('06:00', sm.state_line(_locked(now + 10 * 3600), s_de, now))   # tomorrow: with date
        self.assertIn('24.12.', sm.state_line(_locked(now + 10 * 3600), s_de, now))
        warn = sm.state_line(dict(share_state='warn', share_reason='same AXIP address'), s_de, now)
        self.assertEqual(warn, 'Warnung: ' + T['rt_share_sysop_hint'][0])
        self.assertEqual(sm.state_line(_peer(), s_de, now), '')                         # counter-check
        self.assertEqual(sm.detail_lines(_peer(), s_de, now), [])

    def test_form_and_collect(self):
        form = sm.form(None)
        self.assertEqual(form, {**{k: v for k, v in getNew_axip_share_cfg().items() if k in sm.SWITCHES},
                                **{k: str(v) for k, v in getNew_axip_share_cfg().items() if k in sm.VALUES},
                                'allow': []})
        values = dict(form, enabled=False, lock_fixed=True, anomalies='999', window='abc', recheck_1='15')
        cfg = sm.collect(values)
        self.assertFalse(cfg['enabled'])
        self.assertTrue(cfg['lock_fixed'])
        self.assertEqual(cfg['anomalies'], AXIP_SHARE_LIMITS['anomalies'][2])           # clamped
        self.assertEqual(cfg['window'], AXIP_SHARE_LIMITS['window'][0])                 # not a number: default
        self.assertEqual(cfg['recheck_1'], 15)
        self.assertEqual(cfg['allow'], [])

    def test_allowed_addresses(self):
        """NETROM>GUI-2-9: routing.axip_share.allow, 'ip:port' (IPv6 '[ip]:port'), checked by norm_share_addr"""
        allowed, addr = sm.add_allowed([], ' 192.0.2.10:10093 ')
        self.assertEqual((allowed, addr), (['192.0.2.10:10093'], '192.0.2.10:10093'))
        allowed, addr = sm.add_allowed(allowed, '[2001:db8::1]:10094')
        self.assertEqual(allowed, ['192.0.2.10:10093', '[2001:db8::1]:10094'])
        self.assertEqual(sm.add_allowed(allowed, '192.0.2.10:10093')[0], allowed)            # not twice
        for bad in ('192.0.2.10', 'host:10093', '192.0.2.10:0', '192.0.2.10:99999', ''):
            with self.subTest(bad=bad):
                self.assertEqual(sm.add_allowed(allowed, bad), (allowed, ''))               # counter-check
        self.assertEqual(sm.form({'allow': ['198.51.100.7:10095', 'x']})['allow'], ['198.51.100.7:10095'])
        self.assertEqual(sm.collect(dict(sm.form(None), allow=allowed))['allow'], allowed)


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestLinksTab(_Tk):
    def tab(self, *peers):
        from gui.routing.tab_links import LinksTab
        window = mock.MagicMock()
        with mock.patch(LANG_LINKS, return_value=0):
            tab = LinksTab(self.root, window)
            tab.update_snapshot(_snap(*peers))
        return tab, window

    def test_locked_row_and_button(self):
        tab, _w = self.tab(_peer(_locked(time.time() + 600)), _peer(call='MD3ABC'))
        values = tab.table.tree.item('MD1ABC|1', 'values')
        self.assertIn(s_de('rt_state_share_locked'), values[4])
        self.assertTrue(str(values[-1]).startswith('gesperrt: 3 Auffälligkeiten'), values[-1])
        self.assertIn('nächste Prüfung', values[-1])
        with mock.patch(LANG_LINKS, return_value=0):
            tab.select_item('MD3ABC|1')
            tab._show_detail()
            self.assertTrue(tab._unlock_btn.instate(['disabled']))                       # counter-check
            tab.select_item('MD1ABC|1')
            tab._show_detail()
            self.assertFalse(tab._unlock_btn.instate(['disabled']))
            self.assertIn('MD1ABC MD2ABC', tab._detail.get('1.0', 'end') if hasattr(tab._detail, 'get')
                          else tab._detail.text.get('1.0', 'end'))

    def test_release_asks_and_posts(self):
        tab, window = self.tab(_peer(_locked(time.time() + 600)))
        with mock.patch(LANG_LINKS, return_value=0):
            tab.select_item('MD1ABC|1')
            with mock.patch('gui.routing.tab_links.messagebox.askyesno', return_value=False) as ask:
                tab._share_unlock()
            self.assertEqual(ask.call_args.kwargs.get('default'), 'no')
            window.command.assert_not_called()
            with mock.patch('gui.routing.tab_links.messagebox.askyesno', return_value=True):
                tab._share_unlock()
        window.command.assert_called_once_with('routing.axip_unlock', call='MD1ABC', port_id=1)

    def test_warn_row(self):
        tab, window = self.tab(_peer(dict(share_state='warn', share_reason='same AXIP address',
                                          share_calls=['MD1ABC', 'MD2ABC'])))
        values = tab.table.tree.item('MD1ABC|1', 'values')
        self.assertTrue(str(values[-1]).startswith('Warnung: '), values[-1])
        with mock.patch(LANG_LINKS, return_value=0):
            tab.select_item('MD1ABC|1')
            tab._show_detail()
            self.assertTrue(tab._unlock_btn.instate(['disabled']))
            with mock.patch('gui.routing.tab_links.messagebox.askyesno') as ask:
                tab._share_unlock()
        ask.assert_not_called()
        window.command.assert_not_called()


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestConfigTab(_Tk):
    def build(self, lang=0, width=1280, height=720, cls=None):
        from gui.routing.tab_config import ConfigTab
        cls = cls or ConfigTab
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        ttk.Label(top, text='status').pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        areas = ttk.Notebook(top)
        areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        sub = ttk.Notebook(areas)
        areas.add(sub, text='Area')
        window = mock.MagicMock()
        window.own_station_calls = lambda: ['MD1TES']
        window.popt = None
        tab = cls(sub, window)
        sub.add(tab, text='Tab')
        for _ in range(3):
            top.update()
        return top, tab

    def test_fill_and_collect(self):
        with mock.patch(LANG_CFG, return_value=0):
            top, tab = self.build()
            self.assertEqual(set(tab._share), set(sm.SWITCHES) | set(sm.VALUES))
            tab._share_addr.set('203.0.113.5:10093')
            tab._share_allow_add()
            tab._share_addr.set('not-an-address')
            tab._share_allow_add()                                                       # counter-check
            self.assertIn('not-an-address', str(tab._win.set_status.call_args))
            self.assertEqual(tab._share_addr.get(), 'not-an-address')                  # stays for correction
            tab._share_addr.set('198.51.100.9:10094')
            tab._share_allow_add()
            tab._share_allow.selection_set(1)
            tab._share_allow_del()
            self.assertIn(s_de('rt_cfg_axip_share'), [tab._nb.tab(t, 'text') for t in tab._nb.tabs()])
            tab._share['lock_fixed'].set(True)
            tab._share['recheck_3'].set('240')
            draft = tab._collect()
        top.destroy()
        self.assertTrue(draft['axip_share']['lock_fixed'])
        self.assertEqual(draft['axip_share']['recheck_3'], 240)
        self.assertEqual(draft['axip_share']['allow'], ['203.0.113.5:10093'])
        self.assertTrue(tab._dirty)

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from gui.routing.tab_links import LinksTab
        rows = []
        for lang in range(len(LANG_IND)):
            with mock.patch(LANG_CFG, return_value=lang), mock.patch(LANG_LINKS, return_value=lang):
                for width, height in SIZES:
                    top, tab = self.build(lang, width, height)
                    tab._nb.select(tab._nb.tabs()[-1])           # the new tab
                    for _ in range(2):
                        top.update()
                    rows += [(lang, 'config', width, r) for r in guiCL_fit.overflow(top)]
                    top.destroy()
                    top, tab = self.build(lang, width, height, cls=LinksTab)
                    tab.update_snapshot(_snap(_peer(_locked(time.time() + 600))))
                    top.update()
                    rows += [(lang, 'links', width, r) for r in guiCL_fit.overflow(top)]
                    top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
