import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Settings > Port > Dire Wolf with a NEW port (KOORDINATION>DIREWOLF-65, user 29.12.: the hint list was cut, the
last line half visible; the state in the header cut). The worst case: type DIREWOLF chosen for a new port, no
program, no callsign, no TCP port - nearly every check red, with the core's file check answer. Both conf modes,
11 languages x 6 themes, 100 % and +10 %, at 1280x720 and 1536x810 (the room the settings window leaves), expert values on: nothing
cut (with GUI-2's tab_cuts also no tab row), at most HINT_ROWS one-line hints, the header state whole, the window with all hints (every field wrong at once)
inside 1280x720. The tightest rest goes to the log. Geometry under xvfb. Split into parts (fit_parts): this module
runs part 1, test_gui_dw_newport_fit_r82_p2 part 2."""
import re
import sys
import unittest
from unittest import mock

from fit_parts import check_parts, part
from fit_themes import AWTHEMES, BUILT_IN, THEMES
from settings_fit_base import all_langs
from test_gui_port_settings_scroll import _Tk, ROOMS, port_cfg
from cfg.popt_config import POPT_CFG
from core.ext_process import direwolf_gen as dwg
from core.ext_process import ext_ui_port
from gui.settings.port_settings import direwolf_model as dm

PARTS = 2
SCREEN = (1280, 720)
BAR = 60            # px of the screen a desktop bar and the title bar of the window may take


def every_field_wrong() -> list:
    """ the hints of one instance with every typed value wrong at once: the longest list the window with all hints
        gets. Sample rate, modem, PTT line, FX.25 and IL2P are choices of a list, TXDELAY ... come from the port
        (checked there); every field the page lets you type is wrong here """
    gen = dwg.new_gen(mycall='', adevice='$$', adevice_out='x y@', ptt_type='gpio', ptt_gpio=-5, dcd_gpio=-5,
                      dwait=999)
    inst = dwg.new_instance_cfg(name='a b', exe='', conf_mode='popt', gen=gen, extra_args=['-c'], kiss_port=-1,
                                ready_timeout=1e9, restart_backoff=[])
    answer = ext_ui_port._dw_check(None, inst)
    hints = [('up', 'dw_hint_gen', ()), ('down', 'dw_hint_gen_nocall', ()), ('wait', 'dw_hint_gpio', ('-5',)),
             ('wait', 'dw_txc_hint_nolines', ()), ('wait', 'dw_txc_hint_duplex', ())]
    hints += [('down', 'dw_err_text', (t,)) for t in answer['errors']]
    hints += [('wait', 'dw_err_text', (t,)) for t in answer['warnings']]
    return dm.sorted_hints(hints)


class TestNewPortFits(_Tk):
    PART = (0, PARTS)       # the _p2 module runs the other part

    def cfg(self, typ):
        return port_cfg(1, 'KISSTCP', ('', 0), parm_ext_instance='', parm_StationCalls=[])

    def inst(self, **kw):
        return dwg.new_instance_cfg(name='other')

    def new_tab(self, top):
        """ the tab of a port not saved yet (port id -1), type DIREWOLF chosen in the header """
        from tkinter import ttk
        from types import SimpleNamespace
        from gui.settings.guiPortSettings import PortSetTab
        popt, setting = self.popt('DIREWOLF')
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default', switch_mcast_chb=lambda *a: None)
        nb = ttk.Notebook(top)
        nb.pack(fill='both', expand=True)
        tab = PortSetTab(main, setting, nb, -1)
        nb.add(tab.tab, text='Port')
        tab._type_var.set('DIREWOLF')
        tab._on_type_change()
        if 'p_expert' in tab._vars:             # the expert tab shown too: the widest tab row (DIREWOLF-66)
            tab._vars['p_expert'].set(True)
            tab._show_proto_expert()
        self.settle(top)
        return tab

    def core_file_answer(self, tab, mode):
        """ the mode, and the core's ext.dw_check answer for the page's instance as the page gets it """
        view = tab._dw_view
        view._vars['conf_mode'].set(mode)
        view._update_mode()
        inst, errors = dm.instance_from_form(view._vals(), tab.port_setting)
        self.assertEqual(errors, [])
        view._file_key = dm.file_check_key(inst)
        view._file_check = dict(ext_ui_port._dw_check(None, inst), key=list(view._file_key))
        view._render_hints()
        return view

    def tab_row(self, tab, top, where, note, cut, paged):
        """ GUI-2-154: the inner tab row is a ScrollNotebook - what it shows fits beside the arrows, every tab the
            port has is reached (selected: in the row, nothing cut) """
        from gui.gui_classes import guiCL_fit
        from gui.gui_classes.guiCL_scroll_notebook import ScrollNotebook
        nb = tab._inner_nb
        self.assertIsInstance(nb, ScrollNotebook)
        tabs = nb._shown_by_caller()
        self.assertGreaterEqual(len(tabs), 8, where)        # with the expert and the conf tab
        for path in tabs:
            nb.select(path)
            self.settle(top)
            self.assertIn(path, nb.shown_tabs(), (where, path))
            widths, margin = nb._widths(nb.shown_tabs())
            arrows = nb._arrows.winfo_width() if nb.overflowing() else 0
            note('tab row', nb.winfo_width() - margin - sum(widths) - arrows, where[:4])
            if nb.overflowing():
                paged.add(where[:4])
            cut += [(where, f'tab {path}', r) for r in guiCL_fit.tab_cuts(top)]
        nb.select(tab._inner_pages['ptab_direwolf'])
        self.settle(top)

    def test_new_port(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        from gui.settings.port_settings.common import state_text
        self.assertEqual(THEMES, BUILT_IN + AWTHEMES, 'POPT_FUNK_AWTHEMES_DIR: the six themes')
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        self.assertEqual(__import__('fit_themes').ready(style), THEMES)
        old_theme = style.theme_use()
        worst = every_field_wrong()
        self.assertGreater(len(worst), 15)
        cut, rest, paged = [], {}, set()

        def note(what, value, where):
            if what not in rest or value < rest[what][0]:
                rest[what] = (value, where)
        try:
            combos = part([(s, t) for s in (1.0, 1.1) for t in THEMES], self.PART)
            self.assertTrue(combos)
            for scale, theme in combos:
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, scale)
                style.theme_use(theme)
                font = tkfont.nametofont('TkDefaultFont')
                for lang in all_langs():
                    for room in ROOMS:
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            top = self.window(*room)
                            tab = self.new_tab(top)
                            for mode in ('popt', 'own'):
                                where = (scale, theme, lang, room, mode)
                                view = self.core_file_answer(tab, mode)
                                page = tab._inner_pages['ptab_direwolf']
                                tab._inner_nb.select(page)
                                self.settle(top)
                                lines = [c for c in view._hint_frame.winfo_children() if c.winfo_ismapped()]
                                self.assertGreater(len(lines), 1, where)
                                self.assertLessEqual(len(lines), dm.HINT_ROWS, where)
                                for line in lines:          # one line each
                                    self.assertLess(line.winfo_reqheight(), font.metrics('linespace') * 1.6,
                                                    (where, line.cget('text')))
                                note('page height', page.winfo_height() - page.winfo_reqheight(), where)
                                note('page width', page.winfo_width() - page.winfo_reqwidth(), where)
                                for path in guiCL_fit.each_tab(top):
                                    cut += [(where, path, r) for r in guiCL_fit.overflow(top)]
                                if mode == 'popt':          # the widest row: the conf tab is shown
                                    self.tab_row(tab, top, where, note, cut, paged)
                            head = tab._head
                            x, _y, w, _h = head.grid_bbox(0, 0, 3, 0)
                            need = font.measure(state_text('off', tab._get('pset_state_new')))
                            note('header state', head.winfo_width() - x - w - 4 - need, where[:4])
                            if room == ROOMS[0]:
                                view._hints = worst
                                view._show_all_hints()
                                win = view._hints_win
                                self.settle(win)
                                note('all hints width', SCREEN[0] - win.winfo_reqwidth(), where[:3])
                                note('all hints height', SCREEN[1] - BAR - win.winfo_reqheight(), where[:3])
                                win.geometry(f'{win.winfo_reqwidth()}x{win.winfo_reqheight()}')
                                self.settle(win)
                                cut += [(where[:3], 'all hints', r) for r in guiCL_fit.overflow(win)]
                                view._close_hints()
                            top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        print('\nDire Wolf new port, tightest rest (px): ' + ', '.join(
            f'{what} {value} {where}' for what, (value, where) in sorted(rest.items())), file=sys.stderr)
        print(f'inner tab row pages with arrows in {len(paged)} of {len(combos) * len(all_langs()) * len(ROOMS)}: '
              + ', '.join(sorted(f'{s} {t} {l} {r[0]}' for s, t, l, r in paged)), file=sys.stderr)
        short = {what: value for what, (value, _w) in rest.items() if value < 0}
        self.maxDiff = None
        self.assertEqual(short, {})
        self.assertEqual(sorted({(w[:3], re.sub(r'toplevel\d+', 'top', str(r[0]))) for w, _p, r in cut}), [],
                         f'{len(cut)} cut')


class TestParts(unittest.TestCase):
    def test_all_parts_there(self):
        check_parts(self, 'test_gui_dw_newport_fit_r82', PARTS)


if __name__ == '__main__':
    unittest.main()
