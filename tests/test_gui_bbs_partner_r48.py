"""R48 (user, KOORDINATION>GUI-142): BBS settings, tab Partner.
1) noConnect on an AXIP port: only the host is needed (incoming check), the UDP port may stay empty; an empty host
   gets a suggestion from the user DB / MH of the port, never loopback or an address heard over a digipeater.
2) Via stays editable with noConnect (it was greyed out: neither delete nor set).
Calls MD<n>xxx, addresses 192.0.2.x / example names only. The GUI part needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime
from tkinter import ttk
from types import SimpleNamespace

from bbs import bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_FWD_cfg
from gui.bbs_gui.bbs_settings import partner_model as pm
from log_assert import assert_no_logs

import test_bbs_settings_bs3 as _bs3

PORTS = {0: 'KISSTCP', 3: 'AXIP'}


def _mh(call, host, port=10093, route=(), seen=(2026, 12, 20, 10, 0)):
    return SimpleNamespace(own_call=call, axip_add=(host, port), route=list(route), last_seen=datetime(*seen))


class TestModelRules(unittest.TestCase):
    def _errors(self, **kw):
        entry = dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=3)
        entry.update(kw)
        return [e[:2] for e in chk.check_partner('MD2BBS', entry, PORTS, ('MD1BBS',))[0]]

    def test_no_connect_needs_host_only(self):
        self.assertEqual(self._errors(noConnect=True, axip_add=('192.0.2.7', 0)), [])
        self.assertIn(('axip_add', 'bbs_err_axip_host'), self._errors(noConnect=True, axip_add=('', 0)))

    def test_no_connect_given_port_still_checked(self):
        self.assertIn(('axip_add', 'bbs_err_axip_port'),
                      self._errors(noConnect=True, axip_add=('192.0.2.7', 70000)))

    def test_outgoing_still_needs_port(self):
        self.assertIn(('axip_add', 'bbs_err_axip_port'), self._errors(axip_add=('192.0.2.7', 0)))

    def test_via_open_with_no_connect(self):
        states = pm.field_states(dict(noConnect=True, port_id='0'), PORTS)
        self.assertTrue(states['via_calls'])
        self.assertFalse(states['schedule'])
        self.assertFalse(states['conn_script'])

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
        tab = self._tab(mh=[_mh('MD2BBS', '127.0.0.1', seen=(2026, 12, 23)), _mh('MD2BBS', '192.0.2.20', 0)],
                        port_id=3, noConnect=True, axip_add=('', 0))
        self.assertEqual(tab._vars['axip_host'].get(), '192.0.2.20')
        self.assertEqual(tab._vars['axip_port'].get(), '')
        self.assertIn('MH', tab._axip_tip_text())
        self.assertTrue(tab.has_changes())
        tab.save_config()
        self.assertEqual(tab.errors, [])
        self.assertEqual(self.cfg['fwd_bbs_cfg']['MD2BBS']['axip_add'], ('192.0.2.20', 0))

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


for _name in [n for n in dir(_bs3._Base) if n.startswith('test')]:
    setattr(TestEditor, _name, None)

if __name__ == '__main__':
    unittest.main()
