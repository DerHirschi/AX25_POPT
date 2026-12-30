import cli  # noqa: F401  (import order: avoids circular imports)
"""C7 (user 29.12., gap audit LUECKEN_AUDIT_GESAMT C7, KOORDINATION>GUI-288 4): the periodic station dump (log_cfg
dump_on / dump_min) can be set from afar too - "Fern-admin darf alles": switch + warning + audit instead of a lock.
* Settings > General > Logs shows the dump group in the PRP admin form (source RemoteCfgSource) as well; its
  remote_changes() send log_cfg.dump_on / dump_min, and the PRP admin takes the path (lock_reason '').
* A warning under the switch, everywhere alike (own window, remote GUI, PRP admin: the PRIO 176 comparison sees the
  same page on both sides): it writes on the disk of the station whose PoPT runs; the change is logged (cfg.set:
  cfg_port._audit_area).
* An import still never switches it on (cfg_transfer.IMPORT_NEVER_SWITCHED_ON).
* Fit (KOORDINATION>GUI-290): every language x theme x 100 / +10 % x 1280x720 / 1536x810 rooms, local and PRP form,
  nothing cut; the tightest rest of the warning in px to stderr. Calls MD<n>xxx only."""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.default_config import getNew_maniGUI_parm
from cfg.logger_config import getNew_logging_cfg
from fit_themes import each_theme
from test_cfg_general_settings import TabTest

ROOMS = ((1280 - 216, 720 - 110), (1536 - 216, 810 - 110))      # as test_gui_general_settings_fit


def sections(dump_on=False):
    from cfg.guestbook_cfg import getNew_guestbook_cfg
    gui = dict(getNew_maniGUI_parm(), gui_lang=0, gui_cfg_qth='Testort', gui_cfg_locator='JO40AA')
    return {'gui_main_parm': gui, 'unit_cfg': {}, 'log_cfg': dict(getNew_logging_cfg(), dump_on=dump_on),
            'shutdown_cfg': {'disconnect_timeout': 10}, 'guestbook': getNew_guestbook_cfg()}


class TestRules(unittest.TestCase):
    def test_prp_admin_takes_the_paths(self):
        import prp.prp_admin.prpAdmin_fields as fields
        self.assertEqual(fields.lock_reason('log_cfg.dump_on'), '')
        self.assertEqual(fields.lock_reason('log_cfg.dump_min'), '')

    def test_import_still_never_switches_it_on(self):
        from cfg import cfg_transfer
        self.assertIn(('dump_on',), cfg_transfer.IMPORT_NEVER_SWITCHED_ON['log_cfg'])

    def test_warning_in_every_language(self):
        from fnc.str_fnc import get_strTab
        texts = [get_strTab('cfg_gen_dump_remote_warn', lang) for lang in range(11)]
        self.assertTrue(all(t.startswith('⚠ ') and t != 'cfg_gen_dump_remote_warn' for t in texts), texts)
        self.assertEqual(len(set(texts)), 11)


class TestForms(TabTest):
    def remote_tab(self, dump_on=False, lang=0):
        from gui.settings.cfg_source import RemoteCfgSource
        from gui.settings.guiGeneralSettings import GeneralSettings
        book = ttk.Notebook(self.root)
        tab = GeneralSettings(book, None, source=RemoteCfgSource(sections=sections(dump_on), language=lang))
        book.add(tab, text='x')
        return tab

    def test_local_window_has_switch_and_warning(self):
        self.assertIn('dump_on', self.tab._vars)
        self.assertEqual(self.tab.dump_warn.cget('text'), self.tab._get('cfg_gen_dump_remote_warn'))

    def test_prp_form_has_them_and_sends_the_change(self):
        tab = self.remote_tab()
        self.assertIn('dump_on', tab._vars)
        self.assertEqual(tab.dump_warn.cget('text'), tab._get('cfg_gen_dump_remote_warn'))
        self.assertEqual(tab.remote_changes(), ({}, []))
        tab._vars['dump_on'].set(True)
        tab._vars['dump_min'].set('15')
        self.assertEqual(tab.remote_changes(), ({'log_cfg.dump_on': True, 'log_cfg.dump_min': 15}, []))

    def test_prp_form_switches_it_off(self):
        tab = self.remote_tab(dump_on=True)
        self.assertTrue(tab._vars['dump_on'].get())
        tab._vars['dump_on'].set(False)
        self.assertEqual(tab.remote_changes(), ({'log_cfg.dump_on': False}, []))


@each_theme      # default/clam/alt/classic, awdark/awlight on the test hosts
class TestDumpFit(TabTest):
    def _build(self, lang, room, remote):
        from gui.settings.cfg_source import RemoteCfgSource
        from gui.settings.guiGeneralSettings import GeneralSettings
        top = tk.Toplevel(self.root)
        top.geometry(f'{room[0]}x{room[1]}+0+0')
        book = ttk.Notebook(top)
        book.pack(fill='both', expand=True)
        if remote:
            tab = GeneralSettings(book, None, source=RemoteCfgSource(sections=sections(), language=lang))
        else:
            with mock.patch.object(self.cfg, 'get_guiCFG_language', return_value=lang):
                tab = GeneralSettings(book, self.tab._root_win)
        book.add(tab, text='x')
        for _ in range(3):
            top.update()
        return top, tab

    def test_fit_every_language_room_scale_local_and_prp(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        fonts = {n: tkfont.Font(root=self.root, name=n, exists=True) for n in guiCL_fit.NAMED_FONTS}
        sizes = {n: f.cget('size') for n, f in fonts.items()}
        rows, rests = [], []
        try:
            for scale in (1.0, 1.1):
                for name, size in sizes.items():
                    fonts[name].configure(size=size)
                guiCL_fit.scale_fonts(self.root, scale)
                for lang in sorted(set(LANG_IND.values())):
                    for room in ROOMS:
                        for remote in (False, True):
                            top, tab = self._build(lang, room, remote)
                            why = f'x{scale} lang {lang} {room[0]}x{room[1]} {"prp" if remote else "local"}'
                            warn = tab.dump_warn
                            for path in guiCL_fit.each_tab(top):
                                rows += [(why, path, r) for r in guiCL_fit.overflow(top)]
                                if warn.winfo_ismapped():
                                    rests.append((top.winfo_rootx() + top.winfo_width() - warn.winfo_rootx()
                                                  - warn.winfo_width(), why))
                            top.destroy()
        finally:            # each_theme: the next theme starts from the same sizes
            for name, size in sizes.items():
                fonts[name].configure(size=size)
        self.assertEqual(rows, [])
        self.assertEqual(len({w for _r, w in rests}), 2 * 11 * 2 * 2)      # the warning shown in every case
        low = min(rests)
        sys.stderr.write(f'\nFIT C7 dump warning: {len(rests)} cases, tightest rest {low[0]} px ({low[1]})\n')


if __name__ == '__main__':
    unittest.main()
