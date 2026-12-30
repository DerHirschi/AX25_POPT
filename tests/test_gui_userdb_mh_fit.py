import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>USERDB-26: user DB overview, user DB window and MH window fit 1280x720 and 1536x810 in all eleven
GUI languages, normal and 10 % wider fonts, with long values; no form scroll bar in the window (only lists,
tables, text). Real windows on a stand-in main window; the map is real, no tiles are loaded (cache stand-in).
Calls and values invented (MD<n>xxx)."""
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from datetime import datetime, timedelta
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir

FACTORS = (1.0, 1.1)
LANGS = range(len(LANG_IND))
# GUI-2-108 (mac, Tk 9 aqua: every idle pass ~33 times dearer, TESTWACHE-116): each window test is split into one
# method per font factor and third of the languages - same matrix, blocks of a few minutes on the mac too
LANG_PARTS = 3


class Cheap:
    """ stand-in of the main window parts these windows only call: any attribute is a callable, falsy """

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return Cheap()

    def __call__(self, *_a, **_k):
        return None

    def __bool__(self):
        return False


def root_win(root, udb, mh):
    ais = Cheap(get_symbol_fm_node_tab=lambda c: '')
    aprs = Cheap(get_symbol_fm_node_tab=lambda c: '', aprs_wx_msg_pac={}, get_ais_obj=lambda c: None,
                 tracer_traces_get=lambda: {}, be_tracer_alarm_hist={})
    ph = Cheap(get_userDB=lambda: udb, get_MH=mh, get_aprs_ais=lambda: aprs,
               port_manager=Cheap(ax25_ports={0: Cheap(), 1: Cheap()}))
    icons = Cheap(get_aprs_icon_tab_16=lambda: {}, get_aprs_icon_tab_24=lambda: {}, get_conn_typ_icon_16=lambda: {})
    rw = Cheap(main_win=root, style=ttk.Style(root), style_name='default', guiIcon=icons,
               setting_dx_alarm=tk.BooleanVar(root), setting_auto_tracer=tk.BooleanVar(root),
               get_tracer=lambda: False, get_AIS_mainGUI=lambda: ais, get_PH_mainGUI=lambda: ph,
               get_MapView_cache=lambda: None, get_conn=lambda: None, toplevel_manager=Cheap(), channel_index=0)
    # Fern-S2 order 7: the User-DB windows reach udb only through the facade (UiClient of the main window)
    from userdb_facade_bench import attach_facade
    attach_facade(rw, udb, aprs)
    return rw


def fill_userdb(db, n=60):
    for i in range(n):
        e = db.get_entry('MD%dA%sX' % (i % 10, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[i % 26]), add_new=True)
        e.Name = 'Maximilian-Alexander %d' % i
        e.QTH = 'Langer Ortsname an der Musterstraße %d' % i
        e.LOC = 'JO40AB'
        e.Land = 'DL'
        e.TYP = ('NODE', 'BBS', 'SYSOP', 'DIGI')[i % 4]
        e.Distance = 123.4
        e.PRmail = 'MD1ABC@MD1BBS.#XX.YYY.DEU.EU'
        e.Info = 'Eine lange Notiz ' * 20


def make_mh(n=60):
    from ax25.ax25_util import ax25Statistics
    from ax25.ax25_util.ax25Statistics import MyHeard
    mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
    now = datetime.now()
    mh._MH_db = {}
    for i in range(n):
        e = MyHeard()
        e.own_call, e.port_id, e.port = 'MD%dB%sY' % (i % 10, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'[i % 26]), i % 2, str(i % 2)
        e.first_seen, e.last_seen = now - timedelta(days=1), now - timedelta(minutes=i)
        e.route, e.all_routes, e.to_calls = ['MD9DIG', 'MD8DIG'], [['MD9DIG', 'MD8DIG']], {}
        e.locator, e.distance, e.pac_n = 'JO40AB', 321, i
        mh._MH_db.setdefault(i % 2, {})[e.own_call] = e
    mh._own_bases = (time.monotonic() + 3600, frozenset({'MD1OWN'}))
    return mh


class _NoTiles:
    def get(self, *_a, **_k):
        return None


class TestUserDBAndMHFit(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        patcher = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        patcher.start()
        self.addCleanup(patcher.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        fill_userdb(self.udb)
        self.rw = root_win(self.root, self.udb, make_mh())

    @staticmethod
    def _close(win):
        try:
            win._map_widget.destroy()
        except (tk.TclError, AttributeError):
            pass                        # no map in this window or already gone
        try:
            tk.Toplevel.destroy(win)
        except tk.TclError:
            pass                        # closed by the window itself

    def _fit(self, name, make, known='', factors=FACTORS, langs=LANGS):
        """ known: a widget path part whose rows are reported elsewhere and left out here;
        factors / langs: the part of the matrix this method measures """
        from gui.gui_classes import guiCL_fit
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        bad = []
        try:
            for factor in factors:
                for font, size in sizes.items():
                    tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
                guiCL_fit.scale_fonts(self.root, factor)
                for lang in langs:
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = make()
                        try:
                            bad += [(factor, lang, guiCL_fit.fit_line(name, r)) for r in guiCL_fit.fit_report(win)]
                            bad += [(factor, lang, name, 'scroll', r['where'], r['tab'])
                                    for r in guiCL_fit.scroll_report(win) if r['scrolls']]
                        finally:
                            self._close(win)
        finally:
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        self.assertEqual([], [row for row in bad if not known or known not in ' '.join(map(str, row))])

    def test_mh_window_other_themes(self):
        """ GUI-2>USERDB-7: buttons have more padding in clam/alt - the MH window (APRS tracer tab) fits there too
            (font +10 %, German; the tracer texts are not translated) """
        from gui.guiMH.guiMH import MHWin
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        font_sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                font_sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in __import__('fit_themes').ready(style) if t != 'default']:      # TESTWACHE-174: + aw
                style.theme_use(theme)
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=0):
                    win = MHWin(self.rw)
                    try:
                        bad += [(theme, guiCL_fit.fit_line('mh', r)) for r in guiCL_fit.fit_report(win)]
                    finally:
                        self._close(win)
        finally:
            style.theme_use(theme0)
            for font, size in font_sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        self.assertEqual([], bad)

    def fit_overview(self, **part):
        from gui.UserDB.guiUserDBoverview import UserDBtreeview
        self._fit('userdb_overview', lambda: UserDBtreeview(self.rw), **part)

    def fit_userdb_window(self, **part):
        from gui.UserDB.guiUserDB import UserDB

        def make():
            win = UserDB(self.rw)
            win._select_entry_fm_key('MD1ABX')
            return win
        # the rights tab is a grid on pages since KOORDINATION>RECHTE-20 (no scroll row any more)
        self._fit('userdb', make, **part)

    def fit_userdb_window_save_blocked(self, **part):
        """ L5: the hint 'not saved' at the top of the window fits as well """
        from gui.UserDB.guiUserDB import UserDB
        self.udb._save_blocked = True
        self._fit('userdb_blocked', lambda: UserDB(self.rw), known='.!gui_prp_rights.', **part)

    def fit_mh_window(self, **part):
        from gui.guiMH.guiMH import MHWin
        self._fit('mh', lambda: MHWin(self.rw), **part)

    @staticmethod
    def _cfg_unknown():
        """ TW-176/2 (R82): mh.alarm_cfg without answer - the hint 'not loaded yet', the alarm fields locked """
        from gui.guiMH.mh_facade import FacadeMH
        return mock.patch.multiple(FacadeMH, reload_alarm_cfg=lambda self: False, alarm_cfg_ready=lambda self: False)

    def fit_mh_window_cfg_unknown(self, **part):
        from gui.guiMH.guiMH import MHWin
        with self._cfg_unknown():
            self._fit('mh_cfg_unknown', lambda: MHWin(self.rw), **part)

    def test_mh_window_cfg_unknown_every_theme(self):
        """ TW-176/2: the hint in every theme (awthemes on the test hosts) and language, +10 % """
        from gui.guiMH.guiMH import MHWin
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            for theme in __import__('fit_themes').ready(style):
                style.theme_use(theme)
                with self._cfg_unknown():
                    self._fit(f'mh_cfg_unknown_{theme}', lambda: MHWin(self.rw), factors=(1.1,))
        except AssertionError as ex:
            bad.append(str(ex)[:2000])
        finally:
            style.theme_use(theme0)
        self.assertEqual([], bad)


def _part_test(name, factor, part):
    def test(self):
        getattr(self, 'fit_' + name)(factors=(factor,), langs=LANGS[part::LANG_PARTS])
    test.__doc__ = f'{name}: font factor {factor}, languages {list(LANGS[part::LANG_PARTS])}'
    return test


# test_overview_f10_l0 ... test_mh_window_f11_l2: together the whole matrix of FACTORS x LANGS per window
for _name in ('overview', 'userdb_window', 'userdb_window_save_blocked', 'mh_window', 'mh_window_cfg_unknown'):
    for _factor in FACTORS:
        for _part in range(LANG_PARTS):
            setattr(TestUserDBAndMHFit, f'test_{_name}_f{int(round(_factor * 10))}_l{_part}',
                    _part_test(_name, _factor, _part))

if __name__ == '__main__':
    unittest.main()
