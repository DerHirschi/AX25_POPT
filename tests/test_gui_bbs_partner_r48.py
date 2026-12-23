"""R48 (user, KOORDINATION>GUI-142): BBS settings, tab Partner.
1) An empty AXIP host gets a suggestion from the user DB / MH of the port, never loopback or an address heard over
   a digipeater (the rule 'noConnect needs no address' is DEV-BBS's check_partner, BBS-75).
2) Via stays editable with noConnect (it was greyed out: neither delete nor set); fwd_via_node (BBS-74c) greys
   Via and the AXIP address, the own node finds the way.
3) The editor shows the partner warnings of DEV-BBS (BBS>GUI-54), they never block saving.
Calls MD<n>xxx, addresses 192.0.2.x / example names only. The GUI part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_BBS_FWD_cfg
from gui.bbs_gui.bbs_settings import partner_model as pm
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3

PORTS = {0: 'KISSTCP', 3: 'AXIP'}


def _mh(call, host, port=10093, route=(), seen=(2026, 12, 20, 10, 0)):
    return SimpleNamespace(own_call=call, axip_add=(host, port), route=list(route), last_seen=datetime(*seen))


class TestModelRules(unittest.TestCase):
    def test_via_open_with_no_connect(self):
        states = pm.field_states(dict(noConnect=True, port_id='0'), PORTS)
        self.assertTrue(states['via_calls'])
        self.assertFalse(states['schedule'])
        self.assertFalse(states['conn_script'])

    def test_via_node_greys_via_and_address(self):
        """ BBS-74c: fwd_via_node - the own node finds the way; the connect script stays """
        states = pm.field_states(dict(fwd_via_node=True, port_id='3'), PORTS)
        self.assertFalse(states['via_calls'] or states['axip_host'] or states['axip_port'])
        self.assertTrue(states['conn_script'] and states['schedule'])
        self.assertTrue(pm.field_states(dict(fwd_via_node=False, port_id='3'), PORTS)['axip_host'])

    def test_no_addr_strict_only_without_address(self):
        """ N148: the switch only for an AXIP partner without address; marked while it is off """
        ports = {0: 'AXIP', 1: 'KISSSER'}
        empty = dict(port_id='0', axip_host='')
        st = pm.field_states(empty, ports)
        self.assertTrue(st['axip_no_addr_strict'])
        self.assertTrue(pm.no_addr_open(empty, st))
        self.assertFalse(pm.no_addr_open(dict(empty, axip_no_addr_strict=True), st))
        for form, port_map in ((dict(port_id='0', axip_host='192.0.2.7'), ports), (dict(port_id='1'), ports)):
            st = pm.field_states(form, port_map)
            self.assertFalse(st['axip_no_addr_strict'], form)
            self.assertFalse(pm.no_addr_open(form, st), form)
        # H48F-BBS-1: over the own node without address the runtime takes the partner too - the switch stays usable
        st = pm.field_states(dict(port_id='0', fwd_via_node=True), ports)
        self.assertTrue(st['axip_no_addr_strict'])

    def test_collect_clears_and_sets_via_with_no_connect(self):
        cfg = {'fwd_bbs_cfg': {'MD2BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0,
                                              noConnect=True, via_calls=['MD5DIG'])}}
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        new, errors = pm.collect(cfg, 'MD2BBS', dict(form, via_calls=''), ports=PORTS)
        self.assertEqual(errors, [])
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['via_calls'], [])
        new, errors = pm.collect(cfg, 'MD2BBS', dict(form, via_calls='md6dig md7dig'), ports=PORTS)
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['via_calls'], ['MD6DIG', 'MD7DIG'])


class TestSuggestion(unittest.TestCase):
    def test_userdb_first(self):
        sug = pm.axip_suggestion('MD2BBS', ('192.0.2.5', 10093), [_mh('MD2BBS', '192.0.2.9')])
        self.assertEqual((sug['host'], sug['port'], sug['source']), ('192.0.2.5', 10093, 'userdb'))

    def test_loopback_and_unspecified_never(self):
        for host in ('127.0.0.1', '127.1.2.3', '::1', '0.0.0.0', 'localhost', ''):
            self.assertEqual(pm.axip_suggestion('MD2BBS', (host, 10093), [_mh('MD2BBS', host)]), {}, host)

    def test_mh_direct_newest_any_ssid(self):
        ents = [_mh('MD2BBS', '192.0.2.10', seen=(2026, 12, 1)), _mh('MD2BBS-8', '192.0.2.11', seen=(2026, 12, 22)),
                _mh('MD4BBS', '192.0.2.12', seen=(2026, 12, 23)), _mh('MD2BBS', '127.0.0.1', seen=(2026, 12, 23))]
        sug = pm.axip_suggestion('MD2BBS', ('127.0.0.1', 10093), ents)
        self.assertEqual((sug['host'], sug['source']), ('192.0.2.11', 'mh'))
        self.assertEqual(sug['when'], datetime(2026, 12, 22))

    def test_mh_over_digi_never(self):
        """ heard over the own node (or any digi): the address is the last hop's, not the partner's """
        self.assertEqual(pm.axip_suggestion('MD2BBS', None, [_mh('MD2BBS', '192.0.2.13', route=['MD1NOD'])]), {})

    def test_own_call_never(self):
        self.assertEqual(pm.axip_suggestion('MD1BBS', ('192.0.2.5', 10093), [], own_calls=('MD1BBS-1',)), {})

    def test_host_name_kept(self):
        self.assertEqual(pm.axip_suggestion('MD2BBS', ('bbs.example.org', 10093))['host'], 'bbs.example.org')


class FakeUserDB:
    def __init__(self, axip):
        self.axip = axip

    def get_AXIP(self, call):
        return self.axip if call == 'MD2BBS' else ('', 0)


class FakeMH:
    def __init__(self, ents):
        self.ents = ents

    def get_mh_db_by_port(self, port):
        return {e.own_call: e for e in self.ents} if port == 3 else {}


class TestEditor(_bs3._Base):
    def _tab(self, userdb_axip=('', 0), mh=(), **partner):
        self.cfg['fwd_bbs_cfg']['MD2BBS'].update(partner)
        from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import BBSPartnerSettings
        tab = BBSPartnerSettings(ttk.Notebook(self.root), self.root_win, popt_cfg=_bs3.FakePopt(),
                                 axip_lookup=dict(userdb=FakeUserDB(userdb_axip), mh=FakeMH(list(mh))))
        self.addCleanup(tab.destroy_win)
        return tab

    def test_via_editable_with_no_connect(self):
        tab = self._tab(noConnect=True, via_calls=['MD5DIG'])
        self.assertEqual(tab._call, 'MD2BBS')
        self.assertFalse(tab._widgets['via_calls'].instate(['disabled']))
        tab._vars['via_calls'].set('')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tab.save_config()
        self.assertEqual(tab.errors, [])
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['via_calls'], [])

    def test_suggestion_filled_with_source(self):
        tab = self._tab(mh=[_mh('MD2BBS', '127.0.0.1', seen=(2026, 12, 23)), _mh('MD2BBS', '192.0.2.20', 10095)],
                        port_id=3, noConnect=True, axip_add=('', 0))
        self.assertEqual((tab._vars['axip_host'].get(), tab._vars['axip_port'].get()), ('192.0.2.20', '10095'))
        self.assertIn('MH', tab._axip_tip_text())
        self.assertTrue(tab.has_changes())
        tab.save_config()
        self.assertEqual(tab.errors, [])
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['axip_add'], ('192.0.2.20', 10095))

    def test_typed_host_kept_and_no_source(self):
        tab = self._tab(userdb_axip=('192.0.2.5', 10093), port_id=3, axip_add=('192.0.2.30', 10094))
        self.assertEqual(tab._vars['axip_host'].get(), '192.0.2.30')
        self.assertFalse(tab.has_changes())
        self.assertNotIn('MH', tab._axip_tip_text())

    def test_port_change_to_axip_offers(self):
        tab = self._tab(userdb_axip=('192.0.2.5', 10093))
        self.assertEqual(tab._vars['axip_host'].get(), '')     # KISS port: no address
        axip = [t for t, pid in tab._port_choice.items() if pid == '3'][0]
        tab._vars['port_id'].set(axip)
        tab._port_changed()
        self.assertEqual((tab._vars['axip_host'].get(), tab._vars['axip_port'].get()), ('192.0.2.5', '10093'))


    def test_via_node_switch_no_suggestion(self):
        tab = self._tab(userdb_axip=('192.0.2.5', 10093), port_id=3, fwd_via_node=True, axip_add=('', 0))
        self.assertIn('fwd_via_node', tab._widgets)
        self.assertTrue(tab._vars['fwd_via_node'].get())
        self.assertEqual(tab._vars['axip_host'].get(), '')
        for key in ('via_calls', 'axip_host', 'axip_port'):
            self.assertTrue(tab._widgets[key].instate(['disabled']), key)
        self.assertFalse(tab._btn_script.instate(['disabled']))
        tab._vars['fwd_via_node'].set(False)
        tab._update_states()
        self.assertFalse(tab._widgets['via_calls'].instate(['disabled']))

    def test_no_addr_strict_switch(self):
        """ N148: usable while the AXIP address is empty, ▲ while off, saved """
        # port 3: the AXIP port of the bs3 fixture; noConnect: without an outgoing connect no address (BBS-75)
        tab = self._tab(axip_host='', port_id=3, noConnect=True)
        box, text = tab._widgets['axip_no_addr_strict'], tab._get('bbs_axip_no_addr_strict')
        tab._update_states()
        self.assertFalse(box.instate(['disabled']), 'MD2BBS is on an AXIP port')
        self.assertTrue(str(box.cget('text')).endswith('▲'))
        tab._vars['axip_no_addr_strict'].set(True)
        tab._update_states()
        self.assertEqual(str(box.cget('text')), text)
        tab._vars['axip_host'].set('192.0.2.7')
        tab._mark_no_addr()
        self.assertTrue(box.instate(['disabled']))
        tab._vars['axip_host'].set('')
        tab._mark_no_addr()
        self.assertFalse(box.instate(['disabled']))
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tab.save_config()
        self.assertEqual(tab.errors, [])
        self.assertTrue(self.cfg['fwd_bbs_cfg']['MD2BBS']['axip_no_addr_strict'])
        self.assertIn(tab._get('bbs_axip_no_addr_hint'), tab._axip_tip_text())

    def test_way_hint_in_tooltips_not_a_line(self):
        """ R48b (coordinator, Security + user): the way hint is no line of its own, it is in the tooltips """
        from tkinter import ttk
        tab = self._tab(fwd_in_l4=True)
        hint = tab._get('bbs_fwd_way_hint')

        def labels(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Label):
                    yield str(child.cget('text'))
                yield from labels(child)
        self.assertFalse([t for t in labels(tab) if hint in t])

        def tip_of(widget):
            for tip, _button in tab._tips:
                if tip is not None and tip._widget is widget:
                    return tip.text
            return ''
        self.assertIn(hint, tip_of(tab._widgets['fwd_in_l4']))
        self.assertNotIn('l4_any_ssid', tab._widgets)     # user decision R48b: no such switch
        self.assertIn(tab._get('bbs_tip_call_ssid_in'), tip_of(tab._call_label))
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            self.assertTrue(get_strTab('bbs_tip_call_ssid_in', lang, warning=False).strip(), lang)
        self.assertIn(hint, tab._axip_tip_text())

    def test_warnings_shown_never_block(self):
        """ BBS>GUI-54: Via = own call and an AXIP address on this computer are named, saving goes on """
        from gui.settings.port_settings.common import STATE_SYMBOL
        mark = STATE_SYMBOL['wait']
        tab = self._tab(via_calls=['MD1BBS'])
        via_label = tab._labels['via_calls'][0]
        self.assertTrue(str(via_label.cget('text')).startswith(mark))
        self.assertIn('MD1BBS', '\n'.join(tab._field_warn['via_calls']))
        self.assertFalse(str(tab._labels['axip_host'][0].cget('text')).startswith(mark))
        tab._vars['via_calls'].set('MD5DIG')
        self.assertTrue(tab._widgets['via_calls'].bind('<KeyRelease>'))
        tab._show_warnings()
        self.assertFalse(str(via_label.cget('text')).startswith(mark))
        self.assertEqual(tab._field_warn, {})
        tab._vars['axip_host'].set('127.0.0.1')
        tab._vars['axip_port'].set('10093')
        tab._show_warnings()
        self.assertTrue(str(tab._labels['axip_host'][0].cget('text')).startswith(mark))
        self.assertIn('127.0.0.1', tab._field_warn['axip_host'][0])
        tab.save_config()
        self.assertEqual(tab.errors, [])


class TestViaRepair(_bs3._Base):
    """ R48 F2: 'repair' removes exactly the own calls the warning names, a change saved with Save """
    def test_model_drops_only_given(self):
        self.assertEqual(pm.via_without('MD5DIG,md1bbs MD1BBS-7 MD6DIG', ['MD1BBS', 'MD1BBS-7']), 'MD5DIG MD6DIG')
        self.assertEqual(pm.via_without('MD5DIG', []), 'MD5DIG')

    def test_button_only_with_warning(self):
        self.cfg['fwd_bbs_cfg']['MD2BBS']['via_calls'] = ['MD5DIG', 'MD1BBS', 'MD3STA-2']
        self.tab._call = ''
        self.tab._select('MD2BBS')
        btn = self.tab._btn_via_repair
        self.assertTrue(btn.grid_info(), 'shown with the warning')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            btn.invoke()
        self.assertEqual(self.tab._vars['via_calls'].get(), 'MD5DIG')
        self.assertFalse(btn.grid_info(), 'gone without the warning')
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['via_calls'], ['MD5DIG', 'MD1BBS', 'MD3STA-2'])
        self.assertTrue(self.tab.has_changes())
        self.tab.save_config()
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['via_calls'], ['MD5DIG'])

    def test_no_button_without_warning(self):
        self.assertFalse(self.tab._btn_via_repair.grid_info())


for _name in [n for n in dir(_bs3._Base) if n.startswith('test')]:
    setattr(TestViaRepair, _name, None)


class TestWindowWarnings(_bs3.TestWindow):
    """ the tab with two warning lines still fits 1280x720 and 1536x810, also +10 % fonts """
    def setUp(self):
        super().setUp()
        self.tab._vars['via_calls'].set('MD1BBS MD1BBS-7')
        self.tab._vars['axip_host'].set('127.0.0.1')
        self.tab._show_warnings()
        self.assertEqual(set(self.tab._field_warn), {'via_calls', 'axip_host'})


    def _reopen(self):
        """ the window again (setUp's patches stay), in the patched language, with the two marks """
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        root_win = self.win._root_win
        if self.win.winfo_exists():
            self.win.destroy_win()
        root_win.toplevel_manager.settings_win = None
        self.win = BBSSettingsMain(root_win)
        self.win.update_idletasks()
        self.tab = self.win._tab_list['fwd_settings']
        self.tab._vars['via_calls'].set('MD1BBS MD1BBS-7')
        self.tab._vars['axip_host'].set('127.0.0.1')
        self.tab._show_warnings()
        self.assertEqual(set(self.tab._field_warn), {'via_calls', 'axip_host'})

    def test_marks_fit_all_languages(self):
        """ the marks widen the labels: 11 languages, +10 % fonts """
        from cfg.constant import LANG_IND
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes.guiCL_fit import fit_report
        from gui.settings.port_settings.common import show_state
        bad = []
        with _bs3.wider_fonts(self.root):
            for lang in sorted(LANG_IND.values()):
                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    self._reopen()
                    self.win._tabControl.select(self.tab)
                    self.win.update()
                    title = self.win._tab_title('fwd_settings').strip()
                    bad += [dict(r, lang=lang) for r in fit_report(self.win) if r['tab'].startswith((title,))]
                    # R48b: also while an input error is shown (its line comes only then)
                    show_state(self.tab._err_label, 'down', self.tab._get('bbs_err_call'))
                    self.win.update()
                    self.assertTrue(self.tab._err_label.grid_info())
                    bad += [dict(r, lang=lang, err=True) for r in fit_report(self.win)
                            if r['tab'].startswith((title,))]
        self.assertEqual(bad, [], bad)


for _name in [n for n in dir(_bs3.TestWindow) if n.startswith('test') and 'fits' not in n]:
    setattr(TestWindowWarnings, _name, None)

for _name in [n for n in dir(_bs3._Base) if n.startswith('test')]:
    setattr(TestEditor, _name, None)

if __name__ == '__main__':
    unittest.main()
