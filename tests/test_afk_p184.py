"""PRIO 184 (rest b2): AFK by itself - the station values afk_variant / afk_min (cfg/station_text_cfg),
text.sysop_active
and the AFK check of the core tasker (core/text_variant_ui_port, agreed with DEV-Core CORE>GUI-61), the GUI's
reporter of keys and mouse (gui/guiMain/sysop_active) and the field in Settings > Station > Texts
(gui/settings/station_text_model). Invented calls MD<n>xxx only; the station config is a stand-in."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.station_text_cfg import AFK_MIN_DEFAULT, normalize_station_text_cfg
from cli import station_texts as st
from core import text_variant_ui_port as tv
from core.ui_port.commands import COMMANDS

STATIONS = {'MD1ABC': {'variants': ['kurz', 'afk'], 'afk_variant': 'afk', 'afk_min': 10}, 'MD2XYZ': {}}


class TestCfg(unittest.TestCase):
    def test_normalize(self):
        got = normalize_station_text_cfg({'variants': ['kurz', 'afk'], 'afk_variant': 'afk', 'afk_min': '15'})
        self.assertEqual((got['afk_variant'], got['afk_min']), ('afk', 15))
        for raw_min, want in ((1, 5), (9999, 720), ('x', AFK_MIN_DEFAULT), (True, AFK_MIN_DEFAULT), (None, 30)):
            got = normalize_station_text_cfg({'variants': ['afk'], 'afk_variant': 'afk', 'afk_min': raw_min})
            self.assertEqual(got['afk_min'], want, raw_min)
        self.assertNotIn('afk_variant', normalize_station_text_cfg({'variants': ['kurz'], 'afk_variant': 'afk'}))
        self.assertNotIn('afk_min', normalize_station_text_cfg({'variants': ['kurz'], 'afk_min': 20}))
        self.assertEqual(normalize_station_text_cfg({'afk_variant': '../x'}), {})


class Base(unittest.TestCase):
    def setUp(self):
        p1 = mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', lambda: list(STATIONS))
        p2 = mock.patch('cfg.popt_config.POPT_CFG.get_station_text_cfg',
                        lambda call: normalize_station_text_cfg(STATIONS.get(call, {})))
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)
        for call in STATIONS:
            st.set_active_variant(call, '')
        tv._before.clear()
        self.addCleanup(lambda: [st.set_active_variant(c, '') for c in STATIONS])
        self.events = []
        self.addCleanup(tv.attach(SimpleNamespace(publish=lambda kind, **d: self.events.append((kind, d)))))

    def active(self, at):
        with mock.patch.object(tv.time, 'monotonic', lambda: at):
            COMMANDS['text.sysop_active'].call(None, 'test', {})

    def state(self, call='MD1ABC'):
        return st.get_active_variant(call), st.get_active_origin(call)


class TestAfk(Base):
    def test_no_gui_no_afk(self):
        self.assertEqual(tv.afk_tick(now=1e9), [])
        self.assertEqual(self.state(), ('', ''))

    def test_away_and_back(self):
        self.active(1000.0)
        self.assertEqual(tv.afk_tick(now=1000.0 + 9 * 60), [])
        self.assertEqual(tv.afk_tick(now=1000.0 + 10 * 60), ['MD1ABC'])     # MD2XYZ has no AFK
        self.assertEqual(self.state(), ('afk', 'afk'))
        self.assertEqual(tv.afk_tick(now=1000.0 + 20 * 60), [])             # already
        self.active(5000.0)
        self.assertEqual(self.state(), ('', ''))
        self.assertEqual([d for k, d in self.events if k == 'text_variant'],
                         [{'call': 'MD1ABC', 'variant': 'afk', 'origin': 'afk'},
                          {'call': 'MD1ABC', 'variant': '', 'origin': 'afk'}])

    def test_hand_variant_is_covered_and_given_back(self):
        """ KOORDINATION GUI-602: the AFK covers a variant set by hand and gives it back with its origin """
        st.set_active_variant('MD1ABC', 'kurz', origin='gui')
        self.active(1000.0)
        with self.assertLogs(tv.logger, 'INFO') as log:
            self.assertEqual(tv.afk_tick(now=1e6), ['MD1ABC'])
        self.assertIn('MD1ABC AFK after 10 min, text variant afk', '\n'.join(log.output))     # CORE>GUI-64
        self.assertEqual(self.state(), ('afk', 'afk'))
        self.active(2e6)
        self.assertEqual(self.state(), ('kurz', 'gui'))
        st.set_active_variant('MD1ABC', 'kurz', origin='cli')                 # TEXT VAR the same
        tv.afk_tick(now=2e6 + 3600)
        self.active(3e6)
        self.assertEqual(self.state(), ('kurz', 'cli'))

    def test_a_report_during_the_tick_stops_it(self):
        """ CORE>GUI-64: text.sysop_active between the check and the switch - no AFK right after the return """
        self.active(1000.0)
        real = st.get_active_origin

        def origin(call):
            with tv._afk_lock:
                tv._afk['last'] = 999999.0          # the network thread reports now
            return real(call)
        with mock.patch.object(st, 'get_active_origin', origin):
            self.assertEqual(tv.afk_tick(now=1e6), [])
        self.assertEqual((self.state(), tv._before), (('', ''), {}))

    def test_dx_mode_or_automation_keeps_its_variant(self):
        st.set_active_variant('MD1ABC', 'kurz')                             # DX mode / automation: origin ''
        self.active(1000.0)
        self.assertEqual(tv.afk_tick(now=1e6), [])
        self.assertEqual(self.state(), ('kurz', ''))

    def test_changed_during_the_afk_stays(self):
        st.set_active_variant('MD1ABC', 'kurz', origin='gui')
        self.active(1000.0)
        tv.afk_tick(now=1e6)
        st.set_active_variant('MD1ABC', 'kurz')                             # DX mode took over meanwhile
        self.active(2e6)
        self.assertEqual(self.state(), ('kurz', ''))
        self.assertEqual(tv._before, {})
        st.set_active_variant('MD1ABC', '', origin='cli')
        tv.afk_tick(now=3e6)
        st.set_active_variant('MD1ABC', 'kurz', origin='cli')               # TEXT VAR during the AFK
        self.active(4e6)
        self.assertEqual(self.state(), ('kurz', 'cli'))                     # not the auto from before

    def test_a_start_forgets_the_gui(self):
        self.active(1000.0)
        tv.afk_tick(now=1e6)
        self.addCleanup(tv.attach(SimpleNamespace(publish=lambda *a, **k: None)))     # the core starts again
        self.assertEqual(self.state(), ('', ''))
        self.assertEqual(tv.afk_tick(now=2e6), [])

    def test_a_start_during_the_afk_leaves_no_orphan(self):
        """ GUI-602: a (core) start while AFK gives the variant from before back, nothing remembered stays """
        st.set_active_variant('MD1ABC', 'kurz', origin='gui')
        self.active(1000.0)
        tv.afk_tick(now=1e6)
        self.assertEqual(self.state(), ('afk', 'afk'))
        self.addCleanup(tv.attach(SimpleNamespace(publish=lambda *a, **k: None)))
        self.assertEqual(self.state(), ('kurz', 'gui'))
        self.assertEqual(tv._before, {})
        self.assertEqual(tv.afk_tick(now=2e6), [])                          # no GUI reported since the start

    def test_audit_only_when_a_remote_gui_ends_afk(self):
        """ CORE>GUI-63: no audit line per idle report (commands.AUDIT_OWN_LINE), one 'afk_end' of a remote GUI """
        from core.ui_port.commands import AUDIT_OWN_LINE
        self.assertIn('text.sysop_active', AUDIT_OWN_LINE)
        lines = []
        sec = SimpleNamespace(audit=lambda *a, **k: lines.append((a, k)))
        recs = {'net1': SimpleNamespace(origin='net', account='MD5ABC', peer='192.0.2.5'),
                'local1': SimpleNamespace(origin='local', account='', peer='')}
        with mock.patch('core.ui_port.net_chan.client_rec', lambda core, client: recs.get(client)), \
                mock.patch('core.security.get_security', lambda: sec):
            tv._audit_afk_end(None, 'local1', ['MD1ABC'])
            self.assertEqual(lines, [])
            tv._audit_afk_end(None, 'net1', ['MD1ABC'])
            self.assertEqual(lines, [(('gui', 'afk_end'), {'call': 'MD5ABC', 'ip': '192.0.2.5', 'stations': 'MD1ABC'})])
        with mock.patch('core.ui_port.net_chan.client_rec', side_effect=RuntimeError('x')):
            tv._audit_afk_end(None, 'net1', ['MD1ABC'])                  # never raises

    def test_tick_never_raises(self):
        self.active(1000.0)
        tv._afk['errors'] = 0.0
        with mock.patch.object(tv, '_stations', side_effect=RuntimeError('cfg')), \
                self.assertLogs(tv.logger, 'WARNING'):
            self.assertEqual(tv.afk_tick(now=1e6), [])

    def test_registered_and_in_the_core_tasker(self):
        cmd = COMMANDS['text.sysop_active']
        self.assertEqual((cmd.role, cmd.local_only), ('operator', False))
        from core.core_tasker import PoPTCoreTasker as CoreTasker
        self.assertIn('self._afk_task', inspect.getsource(CoreTasker._30sec_task))
        with mock.patch.object(tv, 'afk_tick') as tick:
            CoreTasker._afk_task()
        tick.assert_called_once_with()


class TestReporter(unittest.TestCase):
    def test_once_a_minute(self):
        from gui.guiMain import sysop_active as sa
        now = [100.0]
        sent = []
        with mock.patch('gui.guiMain.ui_access.core_call', lambda owner, name, **a: sent.append(name) or 1):
            rep = sa.SysopActive(object(), clock=lambda: now[0])
            for t in (100.0, 110.0, 159.0, 160.0, 161.0, 300.0):
                now[0] = t
                rep.on_input()
        self.assertEqual(sent, ['text.sysop_active'] * 3)
        self.assertEqual(rep.sent, 3)

    def test_never_raises(self):
        from gui.guiMain import sysop_active as sa
        with mock.patch('gui.guiMain.ui_access.core_call', side_effect=RuntimeError('x')):
            sa.SysopActive(object()).on_input()

    def test_fire_and_forget_and_bindings(self):
        from gui.guiMain import sysop_active as sa
        from gui.guiMain.ui_access import FIRE_AND_FORGET
        self.assertIn('text.sysop_active', FIRE_AND_FORGET)
        bound = []
        win = SimpleNamespace(bind_all=lambda seq, fnc, add='': bound.append((seq, add)))
        sa.attach(SimpleNamespace(main_win=win))
        self.assertEqual(bound, [(s, '+') for s in sa.SEQUENCES])
        self.assertNotIn('<MouseWheel>', sa.SEQUENCES)        # test_gui_wheel_rule


class TestSettingsModel(unittest.TestCase):
    def form(self, cfg=None):
        from gui.settings import station_text_model as M
        return M, M.form_from_cfg(cfg if cfg is not None else STATIONS['MD1ABC'], lambda _n: '', 'MD1ABC')

    def test_round_trip(self):
        M, form = self.form()
        self.assertEqual((form['afk_variant'], form['afk_min']), ('afk', 10))
        self.assertEqual(M.validate(form), [])
        cfg = M.to_cfg(form)
        self.assertEqual((cfg['afk_variant'], cfg['afk_min']), ('afk', 10))
        form['afk_variant'] = ''
        self.assertNotIn('afk_variant', M.to_cfg(form))

    def test_rename_remove_validate(self):
        M, form = self.form()
        M.rename_variant(form, 'afk', 'weg')
        self.assertEqual(form['afk_variant'], 'weg')
        form['afk_min'] = '3'
        self.assertEqual([k for _f, k, _a in M.validate(form)], ['stx_err_afk_min'])
        M.remove_variant(form, 'weg')
        self.assertEqual(form['afk_variant'], '')
        self.assertEqual(M.validate(form), [])

    def test_no_afk_from_the_factory(self):
        M, form = self.form({})
        self.assertEqual(form['afk_variant'], '')
        self.assertNotIn('afk_variant', M.to_cfg(form))


if __name__ == '__main__':
    unittest.main()
