"""
R80 (KOORDINATION>PRP-114/115, SECURITY>PRP-102, ROUTING_STABILITAET.md 9.4): routing.stability is set by an admin,
local or remote; operator and viewer read only. Saving a weaker stability asks first (cancel is the default), local
and remote alike; a stronger one or none asks nothing. The step-up of a remote admin is the core's (net_admin).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from core.routing.config import getNew_stability_cfg
from gui.routing import stab_model as sm
from tests.display_ok import display_ok


def stab(**kw):
    return dict(getNew_stability_cfg(), **kw)


class TestWeaker(unittest.TestCase):
    def test_nothing_changed_or_stronger(self):
        self.assertEqual(sm.weaker(stab(), stab()), [])
        self.assertEqual(sm.weaker(stab(mode='observe'), stab(mode='active')), [])
        self.assertEqual(sm.weaker(stab(hyst_pct=10), stab(hyst_pct=20)), [])
        self.assertEqual(sm.weaker(stab(trusted=['MD1AAA']), stab(trusted=[])), [])
        self.assertEqual(sm.weaker(stab(demote_hits=50), stab(demote_hits=20)), [])

    def test_weaker(self):
        self.assertEqual(sm.weaker(stab(mode='active'), stab(mode='observe')), ['mode'])
        self.assertEqual(sm.weaker(stab(mode='observe'), stab(mode='off')), ['mode'])
        self.assertEqual(sm.weaker(stab(), stab(trusted=['MD1AAA'])), ['trusted'])
        for key in sm.LOWER_WEAKER:
            low = getNew_stability_cfg()[key] - 1
            self.assertEqual(sm.weaker(stab(), stab(**{key: low})), [key], key)
        for key in sm.HIGHER_WEAKER:
            self.assertEqual(sm.weaker(stab(), stab(**{key: getNew_stability_cfg()[key] + 1})), [key], key)

    def test_every_value_has_a_direction(self):
        """ a new key of STABILITY_LIMITS needs its direction here (and in the core's rule) """
        self.assertEqual(set(sm.LOWER_WEAKER) | set(sm.HIGHER_WEAKER), set(sm.VALUES))
        self.assertFalse(set(sm.LOWER_WEAKER) & set(sm.HIGHER_WEAKER))

    def test_the_same_directions_as_the_core(self):
        """ the dialog asks exactly where the core asks the step-up (DEV-Core 97553d956, SECURITY>PRP-103) """
        from core.ui_port import net_admin
        self.assertEqual(set(net_admin.PROTECT_DOWN['stability']), set(sm.LOWER_WEAKER))
        self.assertEqual(set(net_admin.PROTECT_UP['stability']), set(sm.HIGHER_WEAKER))
        old = stab(mode='active')
        for new in (stab(mode='off'), stab(mode='active', hyst_pct=5), stab(mode='active', trusted=['MD1AAA']),
                    stab(mode='active', demote_hits=99), stab(mode='active', hyst_pct=50)):
            core = sorted(k.split('.', 1)[1] for k in net_admin.routing_widened({'stability': old},
                                                                                 {'stability': new})
                          if k.startswith('stability.'))
            self.assertEqual(core, sorted(sm.weaker(old, new)), new)

    def test_left_out_is_the_default(self):
        self.assertEqual(sm.weaker(None, {}), [])
        self.assertEqual(sm.weaker({'mode': 'active'}, None), ['mode'])


class TestCoreRule(unittest.TestCase):
    """ SECURITY>PRP-102 point 8 over routing.config_apply (the page's save) with the core's rule (97553d956):
    stronger without step-up, weaker with 'switch', operator refused """
    def setUp(self):
        import copy
        import core.ui_port  # noqa: F401  (registers everything)
        from core.ui_port import areas, net_admin
        from test_routing_failclosed_core162 import base
        areas.load()
        self.na = net_admin
        self.stored = base()
        self.stored['stability'] = stab(mode='observe')
        for target, kw in (('_stored', dict(new=lambda area: copy.deepcopy(self.stored) if area == 'routing'
                                            else {})), ('remote_system_on', dict(return_value=False))):
            p = patch.object(net_admin, target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def verdict(self, role='admin', **change):
        import copy
        from core.ui_port.commands import COMMANDS
        draft = copy.deepcopy(self.stored)
        draft['stability'].update(change)
        args = {'draft': draft, 'base': None}
        entry, rec = COMMANDS['routing.config_apply'], NS(account='MD5ADM')
        return self.na.refusal(entry, 'net', role, args, rec), self.na.step_up_need(entry, args, rec)

    def test_stronger_needs_no_step_up(self):
        for change in (dict(mode='active'), dict(hyst_pct=40), dict(echo_hold_s=120), dict(demote_hits=5)):
            self.assertEqual(self.verdict(**change), ('', ''), change)

    def test_weaker_needs_the_step_up(self):
        for change in (dict(mode='off'), dict(hyst_pct=5), dict(trusted=['MD1AAA']), dict(new_dest_max=900)):
            self.assertEqual(self.verdict(**change), ('', 'switch'), change)

    def test_operator_and_viewer_refused(self):
        for role in ('operator', 'viewer'):
            self.assertNotEqual(self.verdict(role=role, mode='active')[0], '', role)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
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

    def config(self, client):
        from gui.routing import tab_config
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        nb.pack(fill=tk.BOTH, expand=True)
        window = MagicMock()
        window.link_addresses = lambda: {}
        window.port_choices.return_value = {1: ('P1', 'KISS')}
        window.has_routing.return_value = True
        with patch.object(tab_config, 'ui_client_of', lambda _win: client):
            tab = tab_config.ConfigTab(nb, window)
        nb.add(tab, text='tab')
        top.update_idletasks()
        tab._base = dict(tab._base or {}, stability=stab(mode='active'))
        tab._cfg = dict(tab._cfg or {}, stability=stab(mode='active'))
        return tab, window

    def save(self, tab, answer):
        from gui.routing import tab_config
        with patch.object(tab_config.messagebox, 'askokcancel', return_value=answer) as ask:
            tab._save()
        return ask

    def test_remote_admin_edits(self):
        tab, _w = self.config(NS(origin='net', role='admin'))
        self.assertNotIn('disabled', tab._stab_mode.state())
        tab._stab_mode.current(sm.MODES.index('observe'))
        self.assertEqual(tab._collect()['stability']['mode'], 'observe')

    def test_remote_operator_reads(self):
        tab, _w = self.config(NS(origin='net', role='operator'))
        self.assertIn('disabled', tab._stab_mode.state())

    def test_weaker_asks_and_cancel_saves_nothing(self):
        for origin in ('local', 'net'):
            tab, window = self.config(NS(origin=origin, role='admin'))
            tab._stab_mode.current(sm.MODES.index('off'))
            ask = self.save(tab, False)
            self.assertEqual(ask.call_count, 1, origin)
            self.assertEqual(ask.call_args.kwargs.get('default'), 'cancel')
            self.assertIn('mode', ask.call_args.args[1])
            sent = [c for c in window.command.call_args_list if c.args and c.args[0] == 'routing.config_apply']
            self.assertEqual(sent, [], origin)

    def test_weaker_ok_saves(self):
        tab, window = self.config(NS(origin='net', role='admin'))
        tab._stab_mode.current(sm.MODES.index('off'))
        self.save(tab, True)
        sent = [c for c in window.command.call_args_list if c.args and c.args[0] == 'routing.config_apply']
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].kwargs['draft']['stability']['mode'], 'off')

    def test_stronger_asks_nothing(self):
        tab, window = self.config(NS(origin='net', role='admin'))
        tab._base['stability'] = stab(mode='observe')
        tab._stab_mode.current(sm.MODES.index('active'))
        ask = self.save(tab, False)
        self.assertEqual(ask.call_count, 0)
        sent = [c for c in window.command.call_args_list if c.args and c.args[0] == 'routing.config_apply']
        self.assertEqual(len(sent), 1)


if __name__ == '__main__':
    unittest.main()
