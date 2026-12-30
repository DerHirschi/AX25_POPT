import cli  # noqa: F401  (import order: avoids circular imports)
"""PRP-135 (R82): the dialog 'Neighbour check ...' (gui/routing/neighbour_dialog.py, model reach_model.py) - the
routing.reach keys of P181 and the quarantine / sysop PN of B15 had no field.

- the model: the form in, reach and the stability part out; a bad value named, never clamped; a port that is gone
  keeps its stored entry; the directions of 'protects less' as net_admin._reach_wider
- the dialog: shows the stored values, gives the form back to the page, read only without the save button
- the page: the button beside the links, the dialog writes into the draft, the save asks for the reach keys too
- param_doc: every key of the dialog points to it (gui=), the texts in 11 languages
Factory values unchanged."""
import copy
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from core.routing.config import REACH_DEFAULTS, getNew_routing_cfg, getNew_reach_cfg, normalize_reach_cfg
from gui.routing import reach_model as rm
from tests.display_ok import display_ok

PORTS = {0: ('AXIP0', 'AXIP'), 1: ('PORT1', 'KISS'), 2: ('PORT2', 'KISS')}


def form(**change) -> dict:
    out = dict(mode='observe', auto_mode='observe', lost_min='90', probe=False, exempt='',
               ports={0: True, 1: True, 2: True}, quarantine=False, sysop_pn=False, quarantine_hits='40',
               quarantine_calls='')
    out.update(change)
    return out


class Model(unittest.TestCase):
    def test_the_factory_form_gives_the_factory_values(self):
        reach, stab, bad = rm.collect(getNew_routing_cfg(), form())
        self.assertEqual((reach, bad), (getNew_reach_cfg(), []))
        self.assertEqual(stab, dict(quarantine=False, sysop_pn=False, quarantine_hits=40, quarantine_calls=[]))
        self.assertEqual(REACH_DEFAULTS['mode'], 'observe')     # nothing changes by default

    def test_values_in(self):
        reach, stab, bad = rm.collect({}, form(mode='strict', auto_mode='soft', lost_min=' 30 ', probe=True,
                                               exempt='md1abc, MD2XYZ md1abc', ports={0: True, 1: False},
                                               quarantine=True, sysop_pn=True, quarantine_hits='7',
                                               quarantine_calls='md3qqq'))
        self.assertEqual(bad, [])
        self.assertEqual(reach, dict(mode='strict', auto_mode='soft', lost_min=30, probe=True,
                                     exempt=['MD1ABC', 'MD2XYZ'], ports={1: False}))
        self.assertEqual(stab, dict(quarantine=True, sysop_pn=True, quarantine_hits=7, quarantine_calls=['MD3QQQ']))
        self.assertEqual(normalize_reach_cfg(reach), reach)     # the core keeps it as it is

    def test_a_bad_value_is_named_not_clamped(self):
        cases = ((dict(lost_min='4'), 'reach.lost_min'), (dict(lost_min='x'), 'reach.lost_min'),
                 (dict(mode='loud'), 'reach.mode'), (dict(auto_mode='off'), 'reach.auto_mode'),
                 (dict(exempt='MD1ABCDEFGH'), 'reach.exempt'), (dict(quarantine_hits='0'), 'stability.quarantine_hits'),
                 (dict(quarantine_calls='TOOLONGCALL'), 'stability.quarantine_calls'))
        for change, key in cases:
            with self.subTest(key=key, change=change):
                self.assertEqual(rm.collect({}, form(**change))[2], [key])

    def test_a_port_that_is_gone_keeps_its_entry(self):
        cfg = {'reach': dict(getNew_reach_cfg(), ports={7: False, 1: False})}
        reach = rm.collect(cfg, form(ports={1: True, 2: False}))[0]
        self.assertEqual(reach['ports'], {7: False, 2: False})

    def test_weaker_has_the_directions_of_the_core(self):
        from core.ui_port.net_admin import _reach_wider
        base = dict(getNew_reach_cfg(), mode='soft', auto_mode='soft', lost_min=60, exempt=['MD1AAA'])
        cases = (dict(mode='observe'), dict(mode='strict'), dict(auto_mode='observe'), dict(lost_min=120),
                 dict(lost_min=30), dict(ports={1: False}), dict(exempt=['MD1AAA', 'MD2BBB']), dict(exempt=[]),
                 dict(probe=True))
        for change in cases:
            new = dict(base, **change)
            with self.subTest(change=change):
                self.assertEqual(rm.weaker({'reach': base}, {'reach': new}), _reach_wider(base, new))
        self.assertEqual(rm.weaker({}, {}), [])

    def test_mode_texts_in_every_language(self):
        from fnc.str_fnc import get_strTab
        for mode in rm.MODES:
            for lang in range(11):
                self.assertTrue(get_strTab(rm.mode_key(mode), lang).strip(), (mode, lang))


class Texts(unittest.TestCase):
    KEYS = ('rt_btn_nbcheck', 'rt_nbc_title', 'rt_nbc_intro', 'rt_nbc_hint', 'rt_nbc_reach', 'rt_nbc_quar',
            'rt_nbc_save_note', 'rt_nbc_bad', 'rt_nbc_close', 'rt_reach_mode_soft', 'rt_reach_mode_strict')

    def test_eleven_languages(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as T
        for key in self.KEYS:
            with self.subTest(key=key):
                self.assertEqual(len(T[key]), 11)
                self.assertTrue(all(t.strip() for t in T[key]))
        self.assertTrue(all('{}' in t for t in T['rt_nbc_bad']))

    def test_every_key_of_the_dialog_points_to_it(self):
        from core.routing import param_doc as D
        keys = [f'reach.{k}' for k in ('mode', 'auto_mode', 'lost_min', 'probe', 'exempt', 'ports.*')]
        keys += [f'stability.{k}' for k in ('quarantine', 'quarantine_hits', 'sysop_pn', 'quarantine_calls')]
        for key in keys:
            with self.subTest(key=key):
                self.assertEqual(D.DOC[key].gui, D._NBC)
                for lang in range(11):
                    self.assertTrue(D.title(key, lang).strip())
                    self.assertTrue(D._t(D.DOC[key].gui, lang).endswith('…'), lang)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Dialog(unittest.TestCase):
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

    def dialog(self, cfg, editable=True):
        from gui.routing.neighbour_dialog import NeighbourCheckDialog
        got = []
        dlg = NeighbourCheckDialog(self.root, cfg, PORTS, lambda r, s: got.append((r, s)), editable=editable)
        self.addCleanup(lambda: dlg.is_destroyed or dlg.destroy())
        dlg.update_idletasks()
        return dlg, got

    def test_shows_the_stored_values_and_gives_them_back(self):
        cfg = getNew_routing_cfg()
        cfg['reach'].update(mode='strict', lost_min=45, exempt=['MD1AAA'], ports={1: False})
        cfg['stability'].update(quarantine=True, quarantine_hits=9, quarantine_calls=['MD2BBB'], sysop_pn=True)
        dlg, got = self.dialog(cfg)
        self.assertEqual(dlg.form(), form(mode='strict', lost_min='45', exempt='MD1AAA', ports={0: True, 1: False,
                                          2: True}, quarantine=True, sysop_pn=True, quarantine_hits='9',
                                          quarantine_calls='MD2BBB'))
        dlg._probe.set(True)
        dlg._save()
        self.assertTrue(dlg.is_destroyed)
        self.assertEqual(got[0][0], dict(cfg['reach'], probe=True))
        self.assertEqual(got[0][1]['quarantine_calls'], ['MD2BBB'])

    def test_a_bad_value_keeps_the_dialog(self):
        dlg, got = self.dialog(getNew_routing_cfg())
        dlg._lost_min.set('2')
        with patch('gui.routing.neighbour_dialog.messagebox.showerror') as error:
            dlg._save()
        self.assertEqual((got, dlg.is_destroyed, error.call_count), ([], False, 1))

    def test_read_only_has_no_save_and_no_field(self):
        dlg, got = self.dialog(getNew_routing_cfg(), editable=False)
        texts, states = [], []

        def walk(w):
            if w.winfo_class() == 'TButton':
                texts.append(str(w.cget('text')))
            for c in w.winfo_children():
                walk(c)
        walk(dlg)
        from fnc.str_fnc import get_strTab
        self.assertNotIn(get_strTab('rt_btn_apply', 1), texts)
        self.assertTrue(all('disabled' in w.state() for w in dlg._widgets))
        dlg._save()
        self.assertEqual(got, [])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Page(unittest.TestCase):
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

    def page(self, client):
        from tkinter import ttk
        from gui.routing import tab_config
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        nb.pack(fill=tk.BOTH, expand=True)
        window = MagicMock()
        window.link_addresses = lambda: {}
        window.port_choices.return_value = {1: ('P1', 'KISS')}
        with patch.object(tab_config, 'ui_client_of', lambda _win: client):
            tab = tab_config.ConfigTab(nb, window)
        nb.add(tab, text='tab')
        top.update_idletasks()
        return tab

    def test_the_dialog_writes_into_the_draft(self):
        tab = self.page(NS(origin='local', role='admin'))
        reach = dict(getNew_reach_cfg(), mode='strict')
        tab._store_neighbour_check(reach, dict(quarantine=True, sysop_pn=True, quarantine_hits=5,
                                               quarantine_calls=['MD1AAA']))
        draft = tab._collect()
        self.assertEqual(draft['reach']['mode'], 'strict')
        self.assertEqual((draft['stability']['quarantine'], draft['stability']['quarantine_hits'],
                          draft['stability']['sysop_pn']), (True, 5, True))

    def test_the_save_asks_for_a_reach_key(self):
        tab = self.page(NS(origin='local', role='admin'))
        draft = copy.deepcopy(tab._base or getNew_routing_cfg())
        draft['reach'] = dict(getNew_reach_cfg(), mode='off')
        with patch('gui.routing.tab_config.messagebox.askokcancel', return_value=False) as ask:
            self.assertFalse(tab._stab_weaker_ok(draft))
        self.assertIn('reach.mode', ask.call_args.args[1])

    def test_the_button_opens_it_read_only_for_an_operator(self):
        from gui.routing import tab_config
        tab = self.page(NS(origin='net', role='operator'))
        with patch.object(tab_config, 'NeighbourCheckDialog') as dlg:
            tab._neighbour_check()
        self.assertIs(dlg.call_args.kwargs['editable'], False)
        tab = self.page(NS(origin='net', role='admin'))
        with patch.object(tab_config, 'NeighbourCheckDialog') as dlg:
            tab._neighbour_check()
        self.assertIs(dlg.call_args.kwargs['editable'], True)


if __name__ == '__main__':
    unittest.main()
