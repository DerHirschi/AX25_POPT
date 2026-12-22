"""
O2 own calls used by foreign stations: notices in the Security Center only (user order 21.12., KOORDINATION).
core/security/own_calls.py (thresholds, queue), engine tick (notice), admin.own_call_known (A8 one-click).
No popup, no ban; one event own_call_foreign per notice (PRIO 61). Calls MD<n>xxx, IPs from RFC 5737, ports 10093+.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import shutil
import tempfile
import unittest
from unittest import mock

from core.security.admin import SecurityAdmin
from core.security.own_calls import OwnCallGuard, normalize_guard_cfg, NOTICE_REPEAT_S
from tests.test_security_core import Clock, make_engine
from tests.test_security_own_calls import frame, OWN, T0
from tests import test_security_gui as base
from gui.security import model


class O2Case(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.g = OwnCallGuard(self.clock)
        self.g.register('test', lambda: list(OWN))
        self.g.apply_cfg({'measure': False, 'warn': True})
        self.clock.add(121)                      # after the startup grace (A2)

    def rx(self, call='MD2SAW-7', port=3, typ='KISSTCP', **kw):
        self.g.rx(frame(call, **kw), port, typ)


class TestConfig(unittest.TestCase):
    def test_default_off(self):
        cfg = normalize_guard_cfg({})
        self.assertEqual((cfg['measure'], cfg['warn'], cfg['count_window_s']), (False, False, 600))

    def test_o1_on_brings_o2(self):
        self.assertTrue(normalize_guard_cfg({'measure': True})['warn'])
        self.assertFalse(normalize_guard_cfg({'measure': True, 'warn': False})['warn'])   # stored choice counts
        self.assertTrue(normalize_guard_cfg({'measure': False, 'warn': True})['warn'])

    def test_warn_alone_switches_the_hooks_on(self):
        g = OwnCallGuard(Clock(T0), {'warn': True})
        self.assertTrue(g.on and g.warn)
        g.apply_cfg({'warn': True}, enabled=False)       # security system off: nothing
        self.assertFalse(g.on or g.warn)


class TestThresholds(O2Case):
    def test_direct_needs_two_in_the_window(self):
        self.rx()
        self.assertEqual(self.g.take_notices(), [])
        self.clock.add(30)
        self.rx()
        out = self.g.take_notices()
        self.assertEqual(len(out), 1)
        ntc = out[0]
        self.assertEqual((ntc['kind'], ntc['severity'], ntc['key']),
                         ('foreign_use', 'warn', 'own_call|MD2SAW-7|p3|direct'))
        self.assertEqual(ntc['text_key'], 'sec_ntc_own_call_direct')
        self.assertEqual((ntc['args']['call'], ntc['args']['port'], ntc['args']['n']), ('MD2SAW-7', 3, 2))
        self.assertEqual(self.g.take_notices(), [])          # taken

    def test_window_runs_out(self):
        self.rx()
        self.clock.add(601)
        self.rx()
        self.assertEqual(self.g.take_notices(), [])
        self.clock.add(10)
        self.rx()
        self.assertEqual(len(self.g.take_notices()), 1)

    def test_connect_at_once(self):
        self.rx(to='MD4NOD', ui=False)
        out = self.g.take_notices()
        self.assertEqual([n['text_key'] for n in out], ['sec_ntc_own_call_connect'])

    def test_throttled_once_a_day_per_call_and_path(self):
        for _i in range(10):
            self.rx()
            self.clock.add(10)
        self.assertEqual(len(self.g.take_notices()), 1)
        self.rx(via=['MD1DIG'], hbits=1)                     # another path: its own notice
        self.rx(via=['MD1DIG'], hbits=1)
        self.assertEqual([n['args']['hop'] for n in self.g.take_notices()], ['MD1DIG'])
        self.clock.add(NOTICE_REPEAT_S)
        self.rx()
        self.rx()
        self.assertEqual(len(self.g.take_notices()), 1)     # next day, still going on: again

    def test_exceptions_as_in_o1(self):
        self.g.tx(frame('MD2SAW-7', rx=False), 3)            # A1 echo
        self.rx()
        self.rx()
        self.rx(typ='TELNET')                                # A3 local
        self.rx(typ='TELNET')
        self.g.apply_cfg({'warn': True, 'known': [{'call': 'MD2SAW-1'}]})   # A8 known
        self.rx('MD2SAW-1')
        self.rx('MD2SAW-1')
        self.assertEqual(self.g.take_notices(), [])
        g = OwnCallGuard(self.clock, {'warn': True})         # A2 startup grace
        g.register('test', lambda: list(OWN))
        g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.assertEqual(g.take_notices(), [])

    def test_shared_port_never_mesh_medium(self):
        self.g.apply_cfg({'warn': True, 'shared_ports': [3]})
        self.rx()
        self.rx()
        self.assertEqual(self.g.take_notices(), [])          # weak (A7): counted only
        self.rx(port=4, typ='MESHTASTIC')
        self.rx(port=4, typ='MESHTASTIC')
        out = self.g.take_notices()
        self.assertEqual((out[0]['severity'], out[0]['args']['level']), ('warn', 'medium'))

    def test_ssid_case_is_check(self):
        self.rx('MD2SAW-9')
        self.rx('MD2SAW-9')
        out = self.g.take_notices()
        self.assertEqual((out[0]['kind'], out[0]['severity'], out[0]['text_key']),
                         ('foreign_ssid', 'info', 'sec_ntc_own_call_ssid'))
        self.assertTrue(self.g.snapshot()['seen'][0]['check'])

    def test_o1_alone_gives_no_notice(self):
        self.g.apply_cfg({'measure': True, 'warn': False})
        self.rx()
        self.rx()
        self.rx('MD2SAW-9')
        self.assertEqual(self.g.take_notices(), [])
        self.assertEqual(self.g.snapshot()['counts']['skipped_ssid'], 1)

    def test_private_fields_stay_inside(self):
        self.rx()
        self.rx()
        for ent in self.g.snapshot()['seen'] + self.g.to_dict()['seen']:
            self.assertFalse({'hits', 'noticed', 'logged'} & set(ent))
        self.assertTrue(self.g.snapshot()['seen'][0]['over'])


class TestEngineAndAdmin(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_o2_')
        self.clock = Clock(T0)
        self.eng = make_engine(self.clock, self.dir)
        self.admin = SecurityAdmin(self.eng)
        self.eng.own_calls.register('test', lambda: list(OWN))
        self.assertEqual(self.admin.set_cfg(dict(self.admin.get_cfg(), own_call_guard={'warn': True})), [])
        self.clock.add(121)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _notices(self, states=('open',)):
        return [n for n in self.eng.notices.list(states=states) if n['area'] == 'own_call']

    def test_notice_from_tick_one_event_no_ban(self):
        oc = self.eng.own_calls
        oc.rx(frame('MD2SAW-7', axip=('192.0.2.7', 10093)), 3, 'AXIP')
        oc.rx(frame('MD2SAW-7', axip=('192.0.2.7', 10093)), 3, 'AXIP')
        self.eng.pump()
        self.eng.tick()
        ntc = self._notices()
        self.assertEqual(len(ntc), 1)
        self.assertEqual((ntc[0]['kind'], ntc[0]['severity']), ('foreign_use', 'warn'))
        self.assertTrue(ntc[0]['ref'].startswith('owncall:MD2SAW-7|p3|direct|'))
        self.assertNotIn('192.0.2.7', repr(ntc[0]))           # path masked
        self.assertEqual(len(self.eng.bans), 0)
        self.eng.pump()                                      # PRIO 61: one event per notice, no IP, path masked
        events = [e for e in self.eng._events if e.get('kind') == 'own_call_foreign']
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]['service'], events[0]['ip'], events[0]['port']), ('ax25', '', 3))
        self.assertEqual((events[0]['detail']['call'], events[0]['detail']['exact']), ('MD2SAW-7', True))
        self.assertNotIn('192.0.2.7', repr(events[0]))
        for _ in range(3):                                   # same call|path again: no new notice, no new event
            oc.rx(frame('MD2SAW-7', axip=('192.0.2.7', 10093)), 3, 'AXIP')
        self.eng.pump()
        self.eng.tick()
        self.eng.pump()
        self.assertEqual(len([e for e in self.eng._events if e.get('kind') == 'own_call_foreign']), 1)
        self.assertEqual(len(self.eng.bans), 0)

    def test_event_failure_keeps_the_notice(self):
        """ B-0318: a failing report never loses the hint (logged, throttled) """
        oc = self.eng.own_calls
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        with mock.patch.object(self.eng, 'report', side_effect=RuntimeError('boom')), \
                mock.patch('core.security.engine.log_throttled') as log:
            self.eng.tick()
        self.assertEqual(len(self._notices()), 1)
        self.assertTrue(log.called)

    def test_known_device_one_click(self):
        oc = self.eng.own_calls
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.eng.tick()
        self.assertEqual(len(self._notices()), 1)
        self.assertEqual(self.admin.own_call_known('md2saw-7', 'p3|direct', hours=24, note='own iGate', who='GUI'),
                         [])
        self.assertEqual(self._notices(), [])
        self.assertEqual(self._notices(('done',))[0]['state_by'], 'GUI')
        known = self.eng.cfg['own_call_guard']['known']
        self.assertEqual((known[0]['call'], known[0]['path'], known[0]['until']),
                         ('MD2SAW-7', 'p3|direct', T0 + 121 + 24 * 3600))
        self.assertIn('sec_own_call_known', [a.get('action') for a in self.eng._audit])
        self.clock.add(NOTICE_REPEAT_S)
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')               # A8 now: no new notice
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.eng.tick()
        self.assertEqual(self._notices(), [])
        self.assertTrue(self.admin.own_call_known_remove('MD2SAW-7', 'p3|direct', who='GUI'))
        self.assertFalse(self.admin.own_call_known_remove('MD2SAW-7', 'p3|direct', who='GUI'))

    def test_notify_callback_events(self):
        got = []
        self.eng.add_own_call_callback(lambda ev: (_ for _ in ()).throw(RuntimeError('boom')))   # never breaks
        self.eng.add_own_call_callback(got.append)
        oc = self.eng.own_calls
        for call in ('MD2SAW-7', 'MD2SAW-9'):
            oc.rx(frame(call, axip=('192.0.2.7', 10093)), 3, 'AXIP')
            oc.rx(frame(call, axip=('192.0.2.7', 10093)), 3, 'AXIP')
        self.eng.tick()
        self.assertEqual([(e['event'], e['call']) for e in got],
                         [('own_call_suspect', 'MD2SAW-7'), ('own_call_check', 'MD2SAW-9')])
        self.assertNotIn('192.0.2.7', repr(got))
        self.assertTrue(all(e['notice_id'] > 0 for e in got))
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.eng.tick()
        self.assertEqual(len(got), 2)                       # below the threshold: nothing

    def test_known_every_path_and_bad_input(self):
        oc = self.eng.own_calls
        for via in ((), ('MD1DIG',)):
            oc.rx(frame('MD2SAW-7', via=list(via), hbits=len(via)), 3, 'KISSTCP')
            oc.rx(frame('MD2SAW-7', via=list(via), hbits=len(via)), 3, 'KISSTCP')
        self.eng.tick()
        self.assertEqual(len(self._notices()), 2)
        self.assertEqual(self.admin.own_call_known('MD2SAW-7', who='CLI MD1ABC'), [])
        self.assertEqual(self._notices(), [])
        self.assertEqual(self.admin.own_call_known('MD2SAW-77')[0][0], 'call')
        self.assertEqual(self.admin.own_call_known('MD2SAW', hours='x')[0][0], 'hours')
        self.assertEqual(self.admin.own_call_known('MD2SAW', hours=-1)[0][0], 'hours')



class TestModel(unittest.TestCase):
    def test_target_fixable_label(self):
        ntc = {'area': 'own_call', 'kind': 'foreign_use', 'state': 'open', 'ref': 'owncall:MD2SAW-7|p3|direct'}
        self.assertEqual(model.notice_target(ntc['ref']), ('owncalls', {'select': 'MD2SAW-7|p3|direct'}))   # C7
        self.assertTrue(model.is_fixable(ntc))
        self.assertEqual(model.own_call_of(ntc), ('MD2SAW-7', 'p3|direct'))
        self.assertEqual(model.fix_label(ntc), model.tr('sec_btn_own_call_known'))
        self.assertFalse(model.is_fixable(dict(ntc, state='done')))
        self.assertFalse(model.is_fixable(dict(ntc, ref='')))
        self.assertEqual(model.fix_label({'area': 'setup'}), model.tr('sec_btn_ntc_fix'))

    def test_texts(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY as T
        args = {'call': 'MD2SAW-7', 'port': 3, 'hop': 'MD1DIG', 'n': 2, 'path': 'p3|MD1DIG'}
        for key in ('sec_ntc_own_call_direct', 'sec_ntc_own_call_digi', 'sec_ntc_own_call_connect',
                    'sec_ntc_own_call_ssid', 'sec_cfg_own_call_warn', 'sec_btn_own_call_known',
                    'sec_own_call_known_confirm', 'sec_done_own_call_known', 'sec_own_call_hint'):
            self.assertEqual(len(T[key]), 11, key)
            self.assertTrue(any(t != T[key][1] for t in T[key][2:]), key)
            for text in T[key]:
                text.format('MD2SAW-7', **args)


class TestO2Window(base.TestWindow):
    def test_switch_notice_and_known_device(self):
        self.win.show('rules', section='system')
        tab = self.win.tabs['rules']
        self.assertTrue(self.wait(lambda: tab._loaded))
        self.assertFalse(tab._oc_warn.get())                 # off by default
        tab._oc_warn.set(True)
        tab._save()
        self.assertTrue(self.wait(lambda: self.eng.own_calls.warn))
        oc = self.eng.own_calls
        oc.register('test', lambda: list(OWN))
        oc.refresh()
        oc._started -= 200
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.win.show('notices')
        ntab = self.win.tabs['notices']
        self.assertTrue(self.wait(lambda: len(ntab._notices) == 1))
        nid = next(iter(ntab._notices))
        ntab._tree.tree.selection_set(nid)
        self.root.update()
        ntab._update_fix()
        self.assertEqual(str(ntab._fix_btn.cget('text')), model.tr('sec_btn_own_call_known'))
        with mock.patch('gui.security.tab_lists.messagebox.askyesnocancel', return_value=None):
            ntab._fix()                                       # cancelled: nothing
        self.assertEqual(self.eng.cfg['own_call_guard']['known'], [])
        with mock.patch('gui.security.tab_lists.messagebox.askyesnocancel', return_value=False):
            ntab._fix()                                       # every path
        self.assertTrue(self.wait(lambda: self.eng.cfg['own_call_guard']['known']))
        self.assertEqual(self.eng.cfg['own_call_guard']['known'][0]['path'], '')
        self.assertTrue(self.wait(lambda: self.eng.notices.list(states=('open',)) == []))

    def test_system_page_does_not_scroll(self):
        try:
            from gui.gui_classes import guiCL_fit as fit
        except ImportError:
            self.skipTest('guiCL_fit not in this base yet (feature/gui)')
        self.win.show('rules', section='system')
        tab = self.win.tabs['rules']
        self.assertTrue(self.wait(lambda: tab._loaded))
        top = self.win._window
        for size in ('1280x720', '1536x810'):
            top.geometry(size)
            top.update()
            self.assertEqual(fit.overflow(top), [], size)


for _name in [n for n in dir(base.TestWindow) if n.startswith('test_')]:
    setattr(TestO2Window, _name, None)


if __name__ == '__main__':
    unittest.main()
