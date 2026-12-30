import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
GCV-2 (Testwache, KOORDINATION>GUI-321): Routing > Konfiguration in the remote GUI - a section the core sends masked
as a whole ('***' for the dict: axip_share, ip without a plain transport; leaks.ADDR_KEY names the key) showed the
factory values, as if they were stored, and the draft carried them. Now its page is locked with a note and the draft
carries the mark back, which the core resolves to the stored value; a plain section is as before.
The core part (axip_share masked as a whole, its eight settings too) is named to the coordination.
Calls MD<n>xxx, addresses RFC 5737.
"""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from core.routing.config import normalize_routing_cfg
from tests.display_ok import display_ok
from fit_themes import each_theme  # noqa: E402


def stored(routing):
    """ the real (local) config mirror, only its routing section from the test - a MagicMock mirror gave long
    '<MagicMock ...>' texts in the other pages """
    return mock.patch('cfg.cfg_mirror.CfgMirror.get_routing_cfg', new=lambda _self: dict(routing), create=True)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMaskedSections(unittest.TestCase):
    """ GCV-2: axip_share (and ip) masked by the core: locked, the mark goes back, nothing of the factory values """

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def build(self, routing):
        from gui.routing.tab_config import ConfigTab
        window = mock.MagicMock()
        window.own_station_calls = lambda: ['MD1OWN']
        window.popt = None
        window.port_choices.return_value = {0: ('P0', 'KISS')}
        nb = ttk.Notebook(self.root)
        with stored(routing):
            tab = ConfigTab(nb, window)
        nb.add(tab, text='Tab')
        self.root.update_idletasks()
        return tab

    @staticmethod
    def inputs(widget):
        out = []
        for child in widget.winfo_children():
            if child.winfo_class() in ('TCheckbutton', 'TSpinbox', 'TEntry', 'TButton', 'TCombobox'):
                out.append(child)
            out += TestMaskedSections.inputs(child)
        return out

    def test_masked_share_locked_and_mark_kept(self):
        routing = normalize_routing_cfg({})
        routing['axip_share'] = '***'
        tab = self.build(routing)
        share = self.inputs(tab._pages['share'])
        self.assertTrue(share and all(w.instate(['disabled']) for w in share))
        self.assertEqual(tab._collect()['axip_share'], '***')         # the core keeps the stored values
        self.assertFalse(all(w.instate(['disabled']) for w in self.inputs(tab._pages['params'])))

    def test_masked_ip_no_crash_and_locked(self):
        routing = normalize_routing_cfg({})
        routing['ip'] = '***'
        routing['axip_share'] = '***'
        tab = self.build(routing)
        self.assertTrue(all(w.instate(['disabled']) for w in self.inputs(tab._pages['ip'])))
        draft = tab._collect()
        self.assertEqual((draft['ip'], draft['axip_share']), ('***', '***'))

    def test_plain_section_shows_its_values(self):
        routing = normalize_routing_cfg({})
        routing['axip_share'] = dict(routing['axip_share'], lock_fixed=True, recheck_3=240,
                                     allow=['203.0.113.5:10093'])
        tab = self.build(routing)
        self.assertTrue(tab._share['lock_fixed'].get())
        self.assertEqual(tab._share['recheck_3'].get(), '240')
        self.assertFalse(any(w.instate(['disabled']) for w in self.inputs(tab._pages['share'])))

    def test_core_resolves_the_mark(self):
        """ the core side as it is (cfg_port / admin.apply_config): a draft with '***' for a section leaves the
        stored section as it is """
        from core.routing.config_check import merge_configs
        stored = normalize_routing_cfg({})
        stored['axip_share'] = dict(stored['axip_share'], lock_fixed=True, recheck_3=240)
        base = normalize_routing_cfg(dict(stored, axip_share='***'))
        draft = normalize_routing_cfg(dict(stored, axip_share='***'))
        merged = normalize_routing_cfg(merge_configs(base, draft, normalize_routing_cfg(stored)))
        self.assertEqual(merged['axip_share'], normalize_routing_cfg(stored)['axip_share'])



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme
class TestFitMasked(unittest.TestCase):
    """ the config tab with both sections masked (note in the state label, every page) and the window's status line
    with the longest lists_cut note: 11 languages x themes, 1280x720 and 1536x810, also 10 % wider fonts """
    SIZES = ((1280, 720), (1536, 810))

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def misfits(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        from gui.routing.tab_config import ConfigTab
        routing = normalize_routing_cfg({})
        routing['ip'] = routing['axip_share'] = '***'
        rows = []
        for lang in range(len(LANG_IND)):
            with mock.patch('gui.routing.tab_config.POPT_CFG.get_guiCFG_language', return_value=lang), \
                    stored(routing):
                for width, height in self.SIZES:
                    top = tk.Toplevel(self.root)
                    top.geometry(f'{width}x{height}+0+0')
                    from fnc.str_fnc import get_strTab
                    status = get_strTab('rt_lists_cut', lang).format(
                        parts='check.pairs.events, check.locklog, check.segments, check.pairs')
                    ttk.Label(top, text=status).pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
                    areas = ttk.Notebook(top)
                    areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                    sub = ttk.Notebook(areas)
                    areas.add(sub, text='Area')
                    window = mock.MagicMock()
                    window.own_station_calls = lambda: ['MD1OWN']
                    window.popt = None
                    window.port_choices.return_value = {}     # as test_gui_routing_fit (Autorouting with
                    tab = ConfigTab(sub, window)                # one port: 102 px too wide at 1280, before too)
                    sub.add(tab, text='Tab')
                    for page in tab._nb.tabs():
                        tab._nb.select(page)
                        for _ in range(2):
                            top.update()
                        rows += [(lang, width, tab._nb.tab(page, 'text'), r) for r in guiCL_fit.overflow(top)]
                    top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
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
