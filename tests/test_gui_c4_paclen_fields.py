import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""C4 (user 29.12., KOORDINATION>CORE-237, CORE>GUI-55): the two settings of the learnt peer PacLen.
* Settings > Database > keep: db_maint_cfg.peer_paclen_auto ("Take over the peer's PacLen"), bool, on from the
  factory; greyed while "Measure peer parameters" (peer_params) is off - it works only with it.
* Settings > Port > AX.25, beside PacLen: port_cfgs.<n>.parm_PacLen_auto_max ("Auto PacLen up to"), 0..256, 0 = by
  port kind (radio 236, IP 256); the range text of PacLen moved into an ⓘ beside its entry.
Labels and help from the config schema (DE / EN like the other schema fields of these pages). Needs DEV-Core's
feat/core-r82-c4-paclen-auto (schema, defaults): picked together.
Fit (KOORDINATION>GUI-290): both pages in every language x theme x 100 / +10 % x the rooms of 1280x720 and 1536x810;
the tightest rest of the new port field in px to stderr. Calls MD<n>xxx only."""
import sys
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.db_cfg import getNew_db_cfg, getNew_db_maint_cfg
from fit_themes import THEMES, each_theme
from gui.settings import db_model as dm
from gui.settings.port_settings import model as pm
from settings_fit_base import PageFitTest, all_langs
from test_gui_port_settings_scroll import ROOMS, _Tk


class TestDbModel(unittest.TestCase):
    def test_field_beside_peer_params(self):
        keys = [k for k, _t in dm.TABS['db_tab_keep']]
        self.assertEqual(keys[keys.index('peer_params') + 1], 'peer_paclen_auto')
        self.assertIn(('peer_paclen_auto', 'bool'), dm.TABS['db_tab_keep'])
        self.assertTrue(dm.label('peer_paclen_auto', 1))

    def test_round_trip(self):
        db, maint = dict(getNew_db_cfg(), backend='sqlite'), getNew_db_maint_cfg()
        form = dm.form_from_cfg(db, maint)
        self.assertIs(form['peer_paclen_auto'], True)                       # on from the factory
        form['peer_paclen_auto'] = False
        _db, new_maint, errors = dm.collect(form, db, maint, 1)
        self.assertEqual(errors, [])
        self.assertIs(new_maint['peer_paclen_auto'], False)


class TestPortModel(unittest.TestCase):
    def collect(self, value):
        from cfg.default_config import getNew_port_cfg
        cfg = dict(getNew_port_cfg(), parm_PortTyp='AXIP', parm_PortParm=('', 10093))
        form = pm.form_from_cfg(cfg)
        self.assertEqual(form['paclen_auto_max'], '0')                      # 0 = by port kind
        form['paclen_auto_max'] = value
        return pm.collect(cfg, form)

    def test_values_and_range(self):
        self.assertEqual(pm.PACLEN_AUTO_RANGE, (0, 256))
        for value, saved in (('0', 0), ('236', 236), ('256', 256)):
            new, errors = self.collect(value)
            self.assertEqual(new.get(pm.PACLEN_AUTO_KEY), saved, errors)
        for bad, error in (('257', 'tn_err_range'), ('-1', 'tn_err_range'), ('x', 'tn_err_number')):
            _new, errors = self.collect(bad)
            self.assertIn(('paclen_auto_max', error), [e[:2] for e in errors], bad)

    def test_schema_texts(self):
        texts = pm.paclen_auto_texts(0)
        self.assertTrue(texts['label'] and texts['help'])
        self.assertNotEqual(texts['label'], pm.paclen_auto_texts(1)['label'])


class TestDbPage(PageFitTest):
    def page(self, peer_params=True):
        from gui.settings.guiDBSettings import DBSettings
        top, page = self.build(DBSettings, *ROOMS[0])
        page._vars['peer_params'].set(peer_params)
        top.update()
        return top, page

    def test_greyed_without_the_measurement(self):
        top, page = self.page()
        box = page._rows['peer_paclen_auto'][0]
        self.assertEqual(str(box.cget('state')), 'normal')
        page._vars['peer_params'].set(False)
        self.assertEqual(str(box.cget('state')), 'disabled')
        page._vars['peer_params'].set(True)
        self.assertEqual(str(box.cget('state')), 'normal')
        top.destroy()

    def test_fit_every_language_theme_scale(self):
        from gui.settings.guiDBSettings import DBSettings
        self.assertEqual(self.misfits(DBSettings, langs=all_langs(), themes=THEMES), [])
        self.assertFitsWiderFonts(DBSettings, langs=all_langs(), themes=THEMES)


@each_theme      # default/clam/alt/classic, awdark/awlight on the test hosts
class TestPortAx25Fit(_Tk):
    TYPES = ('AXIP', 'KISSTCP', 'KISSSER', 'DIREWOLF')

    def test_fit_ax25_tab_every_language_room_scale(self):
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        __import__('fit_themes').ready(ttk.Style(self.root))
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
                        for typ in self.TYPES:
                            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                                top = self.window(*room)
                                tab = self.tab_in(top, typ)
                            why = f'x{scale} lang {lang} {room[0]}x{room[1]} {typ}'
                            cell = tab._paclen_auto_cell
                            for path in guiCL_fit.each_tab(top):
                                self.settle(top)
                                if not cell.winfo_ismapped():
                                    continue
                                rows += [(why, path, r) for r in guiCL_fit.overflow(top)]
                                rests.append((top.winfo_rootx() + top.winfo_width() - cell.winfo_rootx()
                                              - cell.winfo_width(), why))
                            top.destroy()
        finally:            # each_theme: the next theme starts from the same sizes
            for name, size in sizes.items():
                fonts[name].configure(size=size)
        self.assertEqual(rows, [])
        self.assertEqual(len({w for _r, w in rests}), 2 * 11 * 2 * len(self.TYPES))
        low = min(rests)
        sys.stderr.write(f'\nFIT C4 auto PacLen field: {len(rests)} cases, tightest rest {low[0]} px ({low[1]})\n')


if __name__ == '__main__':
    unittest.main()
