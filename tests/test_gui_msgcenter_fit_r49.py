"""R49 fit acceptance of the message center (KOORDINATION, VERGABE): the center at its minimum size and at
1280x720 / 1536x810 with every kind of folder (inbox with a mail, way of the mail on and off, drafts, templates,
rubric, forward queue and its partner, hold), the address book at its minimum size and the two screen sizes, the
compose window at its own size and the two screen sizes, the signatures dialog (PRIO 86 M5); 11 languages,
every theme (built-in and awthemes when present), +10 % fonts, no scroll inside a window. Fakes of the BBS and
UserDB sides from the existing tests.
Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

import test_bbs_settings_bs3 as _bs3
import test_gui_msgcenter_addressbook as _ab
from tests.test_gui_side_pages import _themes
from tests.display_ok import display_ok

FOLDERS = ('pms_in', 'drafts', 'templates', 'rubric:TECHNIK', 'fwd_q', 'partner:MD2BBS', 'hold')


def _minsize(win) -> tuple:
    """ the window's own minimum size, None if it set none. A2/A3 (FIT_FUNDLISTE_R81, Mac aqua): Tk's default is
        not 1x1 everywhere - aqua gives a Toplevel 72x15, so the compose window (no minsize of its own) was measured
        at 72x15 and reported cut by up to 679 px. Compared with a fresh Toplevel of this Tk, not with a number """
    w, h = (int(v) for v in win.minsize())
    import tkinter as tk
    probe = tk.Toplevel(win)
    try:
        default = tuple(int(v) for v in probe.minsize())
    finally:
        probe.destroy()
    return (w, h) if w > 1 and h > 1 and (w, h) != default else None


# KOORDINATION 31.12. (Win VM under load): the fit measures room, not speed - the window's reads may take longer than
# the 3 s of the window tests (test_gui_msgcenter_window.pump) on a slow host
PUMP_S = 30

@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMessageCenterFit(_ab._Base):
    def each(self, check):
        """ check(theme, lang) for every theme and language with fonts +10 % """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        try:
            with _bs3.wider_fonts(self.root):
                for theme in _themes(self.root):
                    style.theme_use(theme)
                    for lang in sorted(LANG_IND.values()):
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            check(theme, lang)
        finally:
            style.theme_use(theme0)

    @staticmethod
    def sizes(win, own=None):
        from gui.gui_classes import guiCL_fit
        first = own or _minsize(win)
        return ((first,) if first else ()) + guiCL_fit.SIZES

    def report(self, bad):
        """ one line per window, size and widget: how often, how far at most, which languages / themes """
        groups = {}
        for r in bad:
            key = (r.get('win'), r['size'], str(r['where']).split('.', 1)[-1][-50:])
            g = groups.setdefault(key, [0, 0, 0, set(), set()])
            g[0] += 1
            g[1], g[2] = max(g[1], r['dx']), max(g[2], r['dy'])
            g[3].add(r['lang'])
            g[4].add(r['theme'])
        self.assertEqual(groups, {}, '\n'.join(
            f'{w} {size} {where}: {n}x, up to {dx}x{dy} px, langs {sorted(langs)}, themes {sorted(themes)}'
            for (w, size, where), (n, dx, dy, langs, themes) in sorted(groups.items())))

    def test_center_every_folder_and_the_way(self):
        from gui.gui_classes import guiCL_fit
        bad = []

        def check(theme, lang):
            win = self.open()
            sizes = self.sizes(win)
            for folder in FOLDERS:
                if not win._tree.exists(folder):
                    continue
                win.show(folder)
                self.pump(win, timeout=PUMP_S)
                if folder == 'pms_in' and win._list.get_children():
                    win._list.selection_set(win._list.get_children()[0])
                    self.pump(win, until=lambda: win._mail is not None, timeout=PUMP_S)
                    # B9 (R83): with the red line 'text incomplete' under the head as well
                    win._show_incomplete({'text_incomplete': True})
                    for route_on in (True, False):
                        win._route_var.set(route_on)
                        win._toggle_route()
                        bad.extend(dict(r, win='center', folder=f'pms_in mail way={route_on} incomplete',
                                        theme=theme, lang=lang) for r in guiCL_fit.fit_report(win, sizes=sizes))
                    win._show_incomplete(win._mail)
                    win._route_var.set(True)
                    win._toggle_route()
                    continue
                bad.extend(dict(r, win='center', folder=folder, theme=theme, lang=lang)
                           for r in guiCL_fit.fit_report(win, sizes=sizes))
            win.destroy_win()
        self.each(check)
        self.report(bad)

    def test_address_book(self):
        from gui.gui_classes import guiCL_fit
        bad = []

        def check(theme, lang):
            win = self.open_book()
            bad.extend(dict(r, win='book', theme=theme, lang=lang)
                       for r in guiCL_fit.fit_report(win, sizes=self.sizes(win)))
            win.destroy_win()
        self.each(check)
        self.report(bad)

    def test_signatures(self):
        """ PRIO 86 M5 (GUI-170): the dialog 'Signatures...' with 20 signatures and long names, the defaults line on
        a long call with SSID """
        from gui.gui_classes import guiCL_fit
        from gui.msgcenter.signature_win import SignatureWin
        from cfg import pms_compose_cfg as pcc
        from cfg.popt_config import POPT_CFG
        sigs = {'sigs': [{'name': f'Signatur {i:02d} ' + 'W' * 18, 'text': 'W' * 90 + '\nOP'}
                         for i in range(pcc.SIG_MAX)], 'default': {'MD1HST-15': {'PN': 'Signatur 00 ' + 'W' * 18}}}
        self.manager.signature_win = None
        bad = []

        def check(theme, lang):
            with mock.patch.object(POPT_CFG, 'get_CFG_by_key', side_effect=lambda k: sigs if k == pcc.SIG_KEY else
                                   {'on': True, 'max_lines': 200, 'cut_old': True}), \
                    mock.patch('gui.msgcenter.signature_win.own_station_calls', return_value=['MD1HST-15']):
                win = SignatureWin(self.root_win)
            win._call_var.set('MD1HST-15')
            win._show_defaults()
            win.update()
            bad.extend(dict(r, win='signatures', theme=theme, lang=lang)
                       for r in guiCL_fit.fit_report(win, sizes=self.sizes(win)))
            win.destroy_win()
        self.each(check)
        self.report(bad)

    def test_minsize_only_the_windows_own(self):
        """ A3: Tk's default minimum (aqua 72x15, X11 1x1) is no size of the window; one it sets is """
        import tkinter as tk
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        self.assertIsNone(_minsize(top))
        top.minsize(900, 500)
        self.assertEqual(_minsize(top), (900, 500))

    def test_compose(self):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        from gui.gui_classes import guiCL_fit
        self.bbs.get_pms_cfg.return_value = {'user': 'MD1HST', 'regio': '#HH.DEU.EU', 'home_bbs': []}
        parent = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default', text_size=10,
                                 get_popt_handler=lambda: SimpleNamespace(get_bbs=lambda: self.bbs),
                                 toplevel_manager=SimpleNamespace(newPMS_MSG_win=None),
                                 on_bbsTab_select=lambda *_a: None)
        bad = []
        # R64 PRIO 90 E6: with the grey mail footer preview (the longest form: version, machine line, extra line)
        from gui.guiMain import ui_access
        block = ('\r\r' + '-' * 40 + '\r** This message is generated with PoPT 2.127.80\r'
                 'PoPT: v=1 sw=2.127.80 cs=4 f=7N\r' + 'X' * 79 + '\r')
        query0 = ui_access.core_query_then

        def core_query_then(owner, name, done, /, **args):
            if name == 'bbs.footer_preview':
                done(True, '', {'text': block, 'on': True})
                return -1
            return query0(owner, name, done, **args)
        patch = mock.patch('gui.guiMain.ui_access.core_query_then', core_query_then)
        patch.start()
        self.addCleanup(patch.stop)

        unfold = mock.patch.object(BBS_newMSG, '_sig_open_cfg', return_value=True)   # R71: worst case, unfolded
        unfold.start()
        self.addCleanup(unfold.stop)

        def check(theme, lang):
            win = BBS_newMSG(parent, {'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC',
                                      'to_bbs': 'MD2BBS', 'subject': 'Wochenrunde', 'msg': 'Hallo'})
            win.update()
            self.assertTrue(win._footer_lbl.winfo_ismapped())
            own = (win.winfo_width(), win.winfo_height())
            bad.extend(dict(r, win='compose', theme=theme, lang=lang)
                       for r in guiCL_fit.fit_report(win, sizes=self.sizes(win, own=_minsize(win) or own)))
            # PRIO 211: the charset choice with its widest Auto entry
            from bbs.bbs_msg_charset import auto_label
            from cfg.constant import ENCODINGS
            win._var_enc_show.set(max((auto_label(e) for e in ENCODINGS), key=len))
            win.update()
            bad.extend(dict(r, win='compose+auto', theme=theme, lang=lang)
                       for r in guiCL_fit.fit_report(win, sizes=self.sizes(win, own=_minsize(win) or own)))
            # PRIO 88 stage 5 (GUI-200): with the attachment line, its longest texts (a bulletin the sysop has
            # off; too big for a bulletin)
            win._attach.paths = [f'/tmp/x/logbuch_station_dezember_{n}_lang.adi' for n in range(32)]
            win._attach.sizes = [16000] * 32
            for typ, plan in (('B', None), ('P', {'parts': 255, 'too_big': True, 'minutes_1200': 99})):
                win._pms_cfg['attach_types'] = ['P']
                win._msg_typ_var.set(typ)
                win._attach_plan.plan = plan
                win._attach_show()
                win.update()
                self.assertTrue(win._attach_frame.winfo_ismapped())
                bad.extend(dict(r, win='compose+attach', theme=theme, lang=lang, typ=typ)
                           for r in guiCL_fit.fit_report(win, sizes=self.sizes(win, own=_minsize(win) or own)))
            win.destroy()
        self.each(check)
        self.report(bad)


if __name__ == '__main__':
    unittest.main()
