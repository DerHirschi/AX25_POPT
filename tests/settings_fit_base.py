"""Helper for the fit tests of the settings pages (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken'):
a page is built WITHOUT the ScrollFrame host of the settings window, in the room the window leaves at 1280x720
and 1536x810, and must fit in every (inner) tab - no cut widget, no form scroll bar - also with 10 % wider fonts
(KOORDINATION 22.12.: DejaVu Sans on Debian and the Pis is wider than the fonts of the test hosts).

The config holds three ports, three stations and three beacons (invented values), so pages with one tab or row
per port/station are measured with content. Geometry under xvfb; skipped without a display."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import MagicMock, patch

# room of a page in the settings window: window minus side navigation, buttons and title (as the General test)
ROOMS = ((1280 - 216, 720 - 110), (1536 - 216, 810 - 110))
CALLS = ('MD1ABC', 'MD2XYZ', 'MD3QWE-7')
# ttk themes the user can choose (KOORDINATION>GUI-2-2, the fit rule holds in every theme): the built-in ones, and
# awdark/awlight where POPT_FUNK_AWTHEMES_DIR names an awthemes folder (GUI-2-101, user 28.12.) - fit_themes
from fit_themes import THEMES, ready as themes_ready  # noqa: E402
from tests.display_ok import display_ok


def all_langs() -> tuple:
    """ every GUI language index (cfg.constant.LANG_IND: DE, EN, NL, FR, ...); with POPT_FUNK_FIT_PART='i.n' every
    n-th of them (fit_parts.env_slice - not inside fit_themes.each_theme, which slices the themes then) """
    from cfg.constant import LANG_IND
    from fit_parts import env_slice
    return tuple(env_slice(sorted(set(LANG_IND.values())), 'langs'))


NAV_FRAME = 32      # px around the navigation column of the settings window: gap 8, window paddings 2 x 10, borders


def tab_column_shift(lang, keys) -> int:
    """ px the navigation column of the settings window (gui/settings/settings_nav.py, R41: one column like the
    statistics window) takes beyond the 216 px ROOMS assume, in language lang: the page room shrinks by that much
    (PT/ES are wider). Measured with the current fonts, so it follows scale_fonts and the font family. """
    import tkinter.font as tkfont
    from gui.settings.settings_nav import nav_rows, nav_width
    font = tkfont.nametofont('TkDefaultFont')
    return max(0, nav_width(nav_rows(keys, lang), font) + NAV_FRAME - (1280 - ROOMS[0][0]))


class _no_patch:
    def __enter__(self):
        return None

    def __exit__(self, *_exc):
        return False


def filled_config() -> dict:
    """ ports, stations and beacons for POPT_CFG._config (patch.dict) """
    from cfg.default_config import getNew_port_cfg, getNew_station_cfg, getNew_BEACON_cfg, getNew_digi_cfg
    ports = {}
    for nr, (typ, parm) in enumerate((('KISSTCP', ('192.0.2.1', 10093)), ('AXIP', ('0.0.0.0', 10094)),
                                      ('KISSSER', ('/dev/ttyUSB0', 9600))), 1):
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=nr, parm_PortName=f'Port {nr} long name', parm_PortTyp=typ, parm_PortParm=parm,
                   parm_StationCalls=list(CALLS[:2]))
        ports[nr] = cfg
    stations = {}
    for call in CALLS:
        cfg = getNew_station_cfg()
        cfg.update(stat_parm_Call=call, stat_parm_Name='Name')
        stations[call] = cfg
    beacons = []
    for nr in range(3):
        cfg = getNew_BEACON_cfg()
        cfg.update(port_id=1 + nr, own_call=CALLS[0], text=f'Beacon text {nr}')
        beacons.append(cfg)
    return dict(port_cfgs=ports, stat_cfgs=stations, beacon_tasks=beacons,
                digi_cfg={call: dict(getNew_digi_cfg()) for call in CALLS})


class PageFitTest(unittest.TestCase):
    """ subclass: fit(page_cls) per page; owner of the page is a MagicMock (the settings window) """

    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        cfg_patch = patch.dict(POPT_CFG._config, filled_config())
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)

    def build(self, page_cls, width, height, owner=None):
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        self.addCleanup(top.destroy)
        notebook = ttk.Notebook(top)
        notebook.pack(fill='both', expand=True)
        page = page_cls(notebook, owner if owner is not None else MagicMock())
        notebook.add(page, text='x')
        for _ in range(3):
            top.update()
        return top, page

    def misfits(self, page_cls, owner=None, prepare=None, langs=None, tab_keys=None, themes=None) -> list:
        """ [(room width, tab path, (where, dx, dy))] of every cut or form scroll bar in both rooms;
        prepare(page) may fill the page first (warnings shown, long state texts);
        langs: GUI language indexes to build the page in (default: the configured one), e.g. all_langs();
        tab_keys: the page keys of the settings window, to narrow the room by the wider tab column of a language;
        themes: ttk themes to build the page in (default: the current one), e.g. THEMES - rows then start with the
        theme """
        if themes:
            style = ttk.Style(self.root)
            theme0 = style.theme_use()
            rows = []
            try:
                for theme in [t for t in themes if t in themes_ready(style)]:
                    style.theme_use(theme)
                    rows += [(theme,) + row for row in self.misfits(page_cls, owner, prepare, langs, tab_keys)]
            finally:
                style.theme_use(theme0)
            return rows
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in (langs or (None,)):
            with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang) if lang is not None \
                    else _no_patch():
                for width, height in ROOMS:
                    if lang is not None and tab_keys:
                        width -= tab_column_shift(lang, tab_keys)
                    top, page = self.build(page_cls, width, height, owner)
                    if prepare is not None:
                        prepare(page)
                        for _ in range(2):
                            top.update()
                    where = width if lang is None else (lang, width)
                    for path in guiCL_fit.each_tab(top):
                        rows += [(where, path, row) for row in guiCL_fit.overflow(top)]
                        rows += [(where, path, ('scroll',) + r[1:]) for r in guiCL_fit.form_scrolls(top)
                                 if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                    top.destroy()
        return rows

    def assertFits(self, page_cls, owner=None, prepare=None, langs=None, tab_keys=None):
        self.assertEqual(self.misfits(page_cls, owner, prepare, langs, tab_keys), [])

    def assertFitsWiderFonts(self, page_cls, owner=None, factor=1.1, prepare=None, langs=None, tab_keys=None,
                             themes=None):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, factor)
            self.assertEqual(self.misfits(page_cls, owner, prepare, langs, tab_keys, themes), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
