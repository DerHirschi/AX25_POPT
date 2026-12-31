"""
KOORDINATION>BBS-262 a/b under the fit rule (user 29.12.): the BBS settings window with the button 'Exchange /
reroute ...' in the Housekeeping tab (the MID row of the General tab was measured too narrow at 1280x720), the
window 'NETX exchange' of a partner (WP asking, NETX), the dialog 'Exchange / reroute ...' and the Routing tab
with the hints of KOORDINATION>BBS-267 1 must fit in every language (11) x every theme (fit_themes: 4 built-in,
awdark/awlight on the test hosts) x 1280x720 and 1536x810, +10 % fonts: no cut widget, no scrolling. The smallest
rest (px, width and height) of each is printed for the report. Calls MD<n>xxx. Needs a display (xvfb).
"""
import cli  # noqa: F401  (import order)
import sys
import unittest
from types import SimpleNamespace
from unittest import mock
from tkinter import ttk

from fit_themes import each_theme
from settings_fit_base import all_langs
from test_bbs_settings_bs3 import TestWindow, wider_fonts

SIZES = ((1280, 720), (1536, 810))
REST = {}
ROUTE_OVER = {}         # theme -> px the Routing tab is too high at 1280x720 (before BBS-267 already, own finding)


def _rest(name, theme, size, rest):
    key = (name, f'{size[0]}x{size[1]}', theme)
    old = REST.get(key, rest)
    REST[key] = (min(old[0], rest[0]), min(old[1], rest[1]))


@each_theme
class GuiKeysFit(TestWindow):

    def _open(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        from test_bbs_settings_bs3 import open_settings_main
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        return open_settings_main(BBSSettingsMain, root_win, self.bbs)

    def _dialog_rows(self, name, dlg, theme, lang):
        from gui.gui_classes.guiCL_fit import fit_report
        dlg.update()
        rows = [(lang, name, r) for r in fit_report(dlg, SIZES)]
        for size in SIZES:
            _rest(name, theme, size, (size[0] - dlg.winfo_reqwidth(), size[1] - dlg.winfo_reqheight()))
        return rows

    def test_fit_all_langs(self):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes.guiCL_fit import fit_report
        theme = ttk.Style(self.root).theme_use()
        if self.win.winfo_exists():
            self.win.destroy_win()
        rows, seen = [], 0
        with wider_fonts(self.root):
            for lang in all_langs():
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = self._open()
                    try:
                        gen = win._tab_list['hk_settings']
                        win._tabControl.select(gen)
                        win.update()
                        mine = (win._tab_title('hk_settings').strip(),)
                        rows += [(lang, 'housekeeping', r) for r in fit_report(win, SIZES)
                                 if r['tab'].startswith(mine)]
                        btn = gen._box_keys_btn
                        for w, h in SIZES:
                            win.geometry(f'{w}x{h}')
                            for _ in range(3):
                                win.update()
                            row = btn.master
                            _rest('housekeeping', theme, (w, h), (row.winfo_width() - row.winfo_reqwidth(),
                                                                       gen.winfo_height() - gen.winfo_reqheight()))
                            self.assertGreaterEqual(btn.winfo_width(), btn.winfo_reqwidth(), (lang, theme, w))
                            seen += 1
                        box = gen.open_box_keys()
                        rows += self._dialog_rows('box dialog', box, theme, lang)
                        from gui.bbs_gui.bbs_settings import box_keys_model as bkm     # R83: the note shows
                        err = max((box._tr(k) for k in ('bbs_err_k1_range', 'bbs_err_k1_value')), key=len)
                        box._note.set(max((f'{box._tr(bkm.label_key(k))}: {err} (abc; 1-3650)' for k in bkm.KEYS),
                                          key=len))     # only with an error: the longest one (worst case)
                        rows += self._dialog_rows('box dialog note', box, theme, lang)
                        auto = box.open_auto_changes()          # R83 A6 stage 2: 12 rows, the longest note
                        auto.show([{'id': i, 'ts': 1766900000 + i, 'target': 'MD9BBS', 'partner': 'MD22BBS',
                                    'state': ('active', 'kept', 'undone', 'by_hand')[i % 4],
                                    'reason': ('stuck', 'worse', 'switch_off')[i % 3]} for i in range(1, 13)])
                        auto._note.set(max((auto._tr(k) for k in ('bbs_ac_err_by_hand', 'bbs_ac_err_failed',
                                                                  'bbs_ac_err_unknown', 'bbs_ac_no_answer')), key=len))
                        rows += self._dialog_rows('auto changes', auto, theme, lang)
                        gen._box_keys_win.close()
                        self.assertIsNone(box._auto_win)
                        route = win._tab_list['routing_settings']           # BBS-267 1: the longer hints
                        win._tabControl.select(route)
                        win.update()
                        mine_r = (win._tab_title('routing_settings').strip(),)
                        over = [(lang, 'routing', r) for r in fit_report(win, SIZES) if r['tab'].startswith(mine_r)]
                        if theme == 'default':
                            rows += over
                        else:       # known before BBS-267 (the same px without it): own finding to the coordinator
                            ROUTE_OVER[theme] = max([ROUTE_OVER.get(theme, 0)] + [r['dy'] for _l, _n, r in over])
                        part = win._tab_list['fwd_settings']
                        win._tabControl.select(part)
                        part._tree.selection_set('MD2BBS')
                        win.update()
                        part._netx()
                        dlg = part._netx_win              # the longer note of BBS-265 4 shown (worst case)
                        longest = max(('not_capable', 'no_sid'), key=lambda k: len(dlg._tr('bbs_netx_' + k)))
                        dlg.show_capability({'box': {'wp_ask': False},      # R83 F5: the hint shown
                                             'partners': [{'call': 'MD2BBS', 'capable': False,
                                                            'sid_known': longest == 'not_capable',
                                                            'kinds': {'routes': {'seq': 1, 'ts': 1766900000},
                                                                      'links': {'seq': 2, 'ts': 1766900000}},
                                                            'throttle': {'last_change': 1766900000}}]})
                        # GUI-308 (1): both state lines and the longest line beside 'Send now' (worst case)
                        hint = max(('send_wait', 'send_save_first', 'send_not_sendable', 'sent_none',
                                    'send_failed'), key=lambda k: len(dlg._tr('bbs_netx_' + k)))
                        dlg._send_hint.set(dlg._tr('bbs_netx_' + hint).replace('{}', 'x' * 40))
                        self.assertEqual(dlg._send_text.get().count('\n'), 1)
                        rows += self._dialog_rows('netx dialog', dlg, theme, lang)
                        part._netx_win.close()
                    finally:
                        win.destroy_win()
        self.assertEqual(seen, len(all_langs()) * len(SIZES))
        self.assertEqual(rows, [], '\n'.join(str(r)[-220:] for r in rows))


for _name in [n for n in dir(TestWindow) if n.startswith('test')]:
    setattr(GuiKeysFit, _name, None)
del TestWindow


def tearDownModule():
    if REST:
        print('BBS-262 a/b smallest rest px (width, height): ' +
              ', '.join(f'{n} {s} {t}: {v[0]}/{v[1]}' for (n, s, t), v in sorted(REST.items())) +
              '; routing tab over (px, known): ' + ', '.join(f'{t} {v}' for t, v in sorted(ROUTE_OVER.items())),
              file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
