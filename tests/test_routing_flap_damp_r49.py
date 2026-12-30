import cli  # noqa: F401  (import order: avoids circular imports)
"""NETROM-110 (R49, user decision 24.12.): flap damping of wobbly links, PoPT extension, off by default.
Spec: doc/protokolle/netrom_popt_deviations.md 3.15. Counter-checks: switched off / below the trigger / outside the
window nothing changes; only way and locally fixed qualities stay unchanged."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing.config import (FLAP_DAMP_LIMITS, getNew_flap_damp_cfg, getNew_routing_cfg,
                                 normalize_flap_damp_cfg, normalize_routing_cfg)
from core.routing.constants import HORIZON, HOST_MASK, INP, LOCAL, LOCAL_M, THENET
from core.routing.flap_damp import FlapDamp
from core.routing.history import FLAP_WINDOW
from core.routing.routing_db import Peer, RoutingDB
from tests.display_ok import display_ok

A, B, C, DEST = 'MD1AAA', 'MD2BBB', 'MD3CCC', 'MD9DST'
ON = dict(on=True)


def _peer(call=A, port=1, typ=INP, **extra):
    return SimpleNamespace(call=call, port_id=port, soll_typ=typ, internal=extra.get('internal', False),
                           cfg_quality=extra.get('cfg_quality', 0))


def _flap(damp, peer, t, gap=60):
    """down at t, up again gap s later (a flap if gap <= FLAP_WINDOW); returns the time of the up"""
    damp.link_down(peer, now=t)
    damp.link_up(peer, now=t + gap)
    return t + gap


class _Log:
    def __init__(self):
        self.changes = []

    def log_change(self, kind, text):
        self.changes.append((kind, text))


def _damp(**cfg):
    log = _Log()
    damp = FlapDamp(SimpleNamespace(db=log))
    damp.configure(dict(ON, **cfg))
    return damp, log


class TestConfig(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(getNew_flap_damp_cfg()['on'])
        self.assertFalse(normalize_routing_cfg(getNew_routing_cfg())['flap_damp']['on'])
        self.assertEqual({k: v[0] for k, v in FLAP_DAMP_LIMITS.items()},
                         dict(flaps=3, window=30, factor=4, factor_max=16, step=10))

    def test_normalize_clamps_and_cap_not_below_start(self):
        cfg = normalize_flap_damp_cfg(dict(on=1, flaps=0, window=9999, factor=16, factor_max=2, step='x'))
        self.assertEqual(cfg, dict(on=True, flaps=2, window=240, factor=16, factor_max=16, step=10))
        self.assertEqual(normalize_flap_damp_cfg('junk'), getNew_flap_damp_cfg())

    def test_schema_and_param_doc(self):
        from core.routing import param_doc as D
        for key in ('on', 'flaps', 'window', 'factor', 'factor_max', 'step'):
            self.assertIn(f'flap_damp.{key}', D.DOC)
        self.assertEqual(D.value_range('flap_damp.factor'), (2, 16))
        self.assertIsNone(D.value_range('flap_damp.on'))


class TestTrigger(unittest.TestCase):
    def test_starts_with_the_third_flap_not_before(self):
        damp, log = _damp()
        peer = _peer()
        t = _flap(damp, peer, 0)
        t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 1)                  # counter-check: 2 flaps
        self.assertEqual(log.changes, [])
        _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 4)
        self.assertEqual(log.changes[0][0], 'flap')

    def test_off_never_damps(self):
        damp, log = _damp(on=False)
        peer = _peer()
        t = 0
        for _ in range(6):
            t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 1)
        self.assertEqual(damp.damped, {})
        self.assertEqual(log.changes, [])

    def test_up_after_the_flap_window_is_no_flap(self):
        damp, _log = _damp()
        peer = _peer()
        t = 0
        for _ in range(5):
            t = _flap(damp, peer, t + 10, gap=FLAP_WINDOW + 1)
        self.assertEqual(damp.factor(peer), 1)
        t = 0
        for _ in range(3):                                      # counter-check: at the limit it is a flap
            t = _flap(damp, peer, t + 10, gap=FLAP_WINDOW)
        self.assertEqual(damp.factor(peer), 4)

    def test_flaps_outside_the_window_drop_out(self):
        damp, _log = _damp(window=30)
        peer = _peer()
        for start in (0, 1000, 2000):                           # first flap older than 30 min at the third
            _flap(damp, peer, start)
        self.assertEqual(damp.factor(peer), 1)
        _flap(damp, peer, 2100)                                 # 3 flaps within 30 min now
        self.assertEqual(damp.factor(peer), 4)

    def test_per_link_call_and_port(self):
        damp, _log = _damp()
        one, other_port, other_call = _peer(A, 1), _peer(A, 2), _peer(B, 1)
        t = 0
        for _ in range(3):
            t = _flap(damp, one, t + 10)
        self.assertEqual(damp.factor(one), 4)
        self.assertEqual(damp.factor(other_port), 1)
        self.assertEqual(damp.factor(other_call), 1)

    def test_up_without_down_is_no_flap(self):
        damp, _log = _damp()
        peer = _peer()
        for t in range(5):
            damp.link_up(peer, now=t)
        self.assertEqual(damp.factor(peer), 1)


class TestSteps(unittest.TestCase):
    def _damped(self, **cfg):
        damp, log = _damp(**cfg)
        peer = _peer()
        t = 0
        for _ in range(3):
            t = _flap(damp, peer, t + 10)
        return damp, log, peer, t

    def test_halves_per_step_and_ends(self):
        damp, log, peer, t = self._damped(step=10)
        damp.tick(now=t + 599)
        self.assertEqual(damp.factor(peer), 4)
        damp.tick(now=t + 600)
        self.assertEqual(damp.factor(peer), 2)
        damp.tick(now=t + 1199)
        self.assertEqual(damp.factor(peer), 2)
        damp.tick(now=t + 1200)
        self.assertEqual(damp.factor(peer), 1)
        self.assertEqual(damp.damped, {})
        self.assertIn('ended', log.changes[-1][1])

    def test_new_flap_doubles_up_to_the_cap_and_restarts_the_step(self):
        damp, _log, peer, t = self._damped(factor_max=16)
        t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 8)
        t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 16)
        t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 16)                 # cap
        damp.tick(now=t + 599)
        self.assertEqual(damp.factor(peer), 16)                 # step started again with the last flap
        damp.tick(now=t + 600)
        self.assertEqual(damp.factor(peer), 8)

    def test_lowered_cap_applies_to_running_damping(self):
        damp, _log, peer, t = self._damped(factor_max=16)
        for _ in range(2):
            t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 16)
        damp.configure(dict(on=True, factor=4, factor_max=8))
        self.assertEqual(damp.factor(peer), 8)

    def test_switching_off_ends_every_damping(self):
        damp, log, peer, _t = self._damped()
        damp.configure(dict(on=False))
        self.assertEqual(damp.factor(peer), 1)
        self.assertEqual(damp.damped, {})
        self.assertIn('switched off', log.changes[-1][1])

    def test_snapshot_and_rows(self):
        damp, _log, peer, t = self._damped()
        self.assertEqual(damp.snapshot(peer), dict(flap_factor=4, flap_next=t + 600))
        self.assertEqual(damp.snapshot(_peer(B)), dict(flap_factor=1, flap_next=0.0))
        row = damp.rows()[0]
        self.assertEqual((row['call'], row['port'], row['factor'], row['flaps']), (A, 1, 4, 3))
        self.assertEqual(damp.view()['cfg']['on'], True)


class TestExempt(unittest.TestCase):
    def test_locally_fixed_qualities_never_damped(self):
        for peer in (_peer(typ=LOCAL), _peer(typ=LOCAL_M), _peer(internal=True), _peer(typ=THENET, cfg_quality=50)):
            damp, log = _damp()
            t = 0
            for _ in range(5):
                t = _flap(damp, peer, t + 10)
            self.assertEqual(damp.factor(peer), 1, peer)
            self.assertEqual(log.changes, [])
        damp, _log = _damp()                                    # counter-check: a plain N- link is damped
        peer = _peer(typ=THENET)
        t = 0
        for _ in range(3):
            t = _flap(damp, peer, t + 10)
        self.assertEqual(damp.factor(peer), 4)


class TestFindBest(unittest.TestCase):
    """the effect sits in RoutingDB.find_best(): choice of the way and broadcasts"""

    def setUp(self):
        self.db = RoutingDB()
        self.damp, _log = _damp()
        self.db.flap_damp = self.damp
        self.a, self.b = Peer(dict(call=A, port_id=1, typ=INP)), Peer(dict(call=B, port_id=1, typ=INP))
        self.a.quality, self.b.quality = 100, 150
        self.db.set_peers([self.a, self.b])

    def _routes(self, qa, qb):
        self.db.update_route(self.a, DEST, qa)
        if qb is not None:
            self.db.update_route(self.b, DEST, qb)

    def _wobble(self, peer, times=3):
        t = 0
        for _ in range(times):
            t = _flap(self.damp, peer, t + 10)

    def test_with_alternative_the_other_way_wins(self):
        self._routes(50, 50)
        self.assertEqual(self.db.find_best(DEST), (150, self.a))      # counter-check: undamped
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST), (200, self.b))      # 150 x4 = 600 > 200

    def test_damped_but_still_best(self):
        self._routes(50, 5000)
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST), (600, self.a))

    def test_only_way_unchanged(self):
        self._routes(50, None)
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST), (150, self.a))
        self._routes(50, 0)                                           # B reports the way dead: only way again
        self.assertEqual(self.db.find_best(DEST), (150, self.a))

    def test_learned_way_is_no_alternative(self):
        """NETROM-111: a fast-learned entry (LEARN, NRR answer) is no other way, like in has_alternative"""
        from core.routing.constants import FLEXNET, LEARN
        flex = Peer(dict(call=C, port_id=1, typ=FLEXNET))             # no NET/ROM class: LEARN stays below HORIZON
        flex.quality = 100
        self.db.set_peers([self.a, flex])
        self._routes(50, None)
        flex.route(DEST).quality = LEARN
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST, HOST_MASK), (150, self.a))   # only real way: unchanged
        self.assertFalse(RoutingDB.is_alternative(flex.routes[DEST], flex))
        self.db.update_route(flex, DEST, 300)                        # counter-check: a reported way
        self.assertTrue(RoutingDB.is_alternative(flex.routes[DEST], flex))
        self.assertEqual(self.db.find_best(DEST, HOST_MASK), (300, flex))      # A x4 = 600

    def test_probation_uses_the_same_rule(self):
        """route_check.has_alternative calls RoutingDB.is_alternative: LEARN and HORIZON ways count for neither"""
        from core.routing.constants import LEARN
        from core.routing.route_check import RouteCheck
        check = RouteCheck.__new__(RouteCheck)
        check.db, check.pairs = self.db, {}
        self._routes(50, None)
        self.b.route(DEST).quality = LEARN
        self.assertFalse(check.has_alternative(DEST, A))
        self.db.update_route(self.b, DEST, HORIZON - 100)              # 59900 + 150: at HORIZON
        self.assertFalse(check.has_alternative(DEST, A))
        self.db.update_route(self.b, DEST, 50)                        # counter-check
        self.assertTrue(check.has_alternative(DEST, A))
        with mock.patch.object(RoutingDB, 'is_alternative', return_value=False) as rule:
            self.assertFalse(check.has_alternative(DEST, A))
        rule.assert_called()

    def test_notthis_and_port_filter_count_for_only_way(self):
        self._routes(50, 50)
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST, notthis=self.b), (150, self.a))
        self.assertEqual(self.db.find_best(DEST, port_ok=lambda port: False), (0, None))

    def test_lock_stays_zero(self):
        self._routes(50, 50)
        self._wobble(self.b)
        self.db.block_route(self.a, DEST)                             # route check lock of the other way
        self.assertEqual(self.db.find_best(DEST), (200, self.b))      # B only way: unchanged, A stays locked
        self.assertEqual(self.db.getquality(self.a.routes[DEST].quality, self.a), 0)

    def test_probation_and_damping_multiply(self):
        self._routes(50, 40000)
        self.db.penalize_route(DEST, A, 4)
        self.db.update_route(self.a, DEST, 50)                        # stored 200 (probation)
        self.assertEqual(self.db.find_best(DEST), (300, self.a))
        self._wobble(self.a)
        self.assertEqual(self.db.find_best(DEST), (1200, self.a))     # (200 + 100) x4

    def test_capped_below_horizon(self):
        self._routes(30000, 30000)
        self._wobble(self.a)
        self._wobble(self.b)
        for _ in range(3):                                            # both x16 -> far beyond HORIZON
            self.damp.link_down(self.a, now=100)
            self.damp.link_up(self.a, now=110)
            self.damp.link_down(self.b, now=100)
            self.damp.link_up(self.b, now=110)
        quality, best = self.db.find_best(DEST)
        self.assertEqual(quality, HORIZON - 1)
        self.assertIsNotNone(best)

    def test_off_no_effect(self):
        self._routes(50, 50)
        self._wobble(self.a)
        self.damp.configure(dict(on=False))
        self.assertEqual(self.db.find_best(DEST), (150, self.a))

    def test_without_damp_object(self):
        self.db.flap_damp = None
        self._routes(50, 50)
        self.assertEqual(self.db.find_best(DEST), (150, self.a))

    def test_broadcast_carries_damped_quality(self):
        """NODES broadcast (_bake_entries) reads find_best(HOST_MASK): the damped value goes out"""
        from ax25.ax25_netrom import netrom_l3
        a, b = Peer(dict(call=A, port_id=1, typ=THENET)), Peer(dict(call=B, port_id=1, typ=THENET))
        a.quality, b.quality = 100, 150
        self.db.set_peers([a, b])
        self.db.add_node(DEST)
        self.db.update_route(a, DEST, 50)
        self.db.update_route(b, DEST, 5000)
        l3 = netrom_l3.NetRomL3.__new__(netrom_l3.NetRomL3)
        l3.db = self.db
        entries = {node.call: (best.call, quality) for node, best, quality in l3._bake_entries()}
        self.assertEqual(entries[DEST], (A, 150))                     # counter-check
        self._wobble(a)
        self.assertEqual(self.db.find_best(DEST, HOST_MASK), (600, a))
        entries = {node.call: (best.call, quality) for node, best, quality in l3._bake_entries()}
        self.assertEqual(entries[DEST], (A, 600))


class TestLocksAndCli(unittest.TestCase):
    def _db(self):
        db = RoutingDB()
        damp, _log = _damp()
        db.flap_damp = damp
        peer = _peer()
        t = 0
        for _ in range(3):
            t = _flap(damp, peer, t + 10)
        return db, damp

    def test_locks_kind_and_code(self):
        from core.routing.locks import FLAP, SRC_FLAP, collect, summarize
        db, _damp_ = self._db()
        entries = [e for e in collect([], None, db) if e['kind'] == FLAP]
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0]['link'], entries[0]['factor'], entries[0]['source']), (A, 4, SRC_FLAP))
        self.assertEqual(summarize(entries)['links'][A]['codes'], 'Fx4')
        db.flap_damp.configure(dict(on=False))                        # counter-check
        self.assertEqual([e for e in collect([], None, db) if e['kind'] == FLAP], [])

    def test_cli_views(self):
        from core.routing import cli_view
        from core.routing.locks import build
        db, damp = self._db()
        text = cli_view.show_flap_damp(damp.view())
        self.assertIn('Flap damping: on', text)
        self.assertIn(A, text)
        self.assertIn('x4', text)
        self.assertEqual(cli_view.show_flap_damp(dict(cfg=dict(on=False), rows=[])), 'Flap damping: off.\r')
        locks = cli_view.show_locks(build([], None, db))
        self.assertIn(f'{A} port 1 damped x4', locks)
        self.assertIn('Fx4', locks)

    def test_gui_lock_line(self):
        from core.routing.locks import build
        from gui.routing import locks_model
        db, _damp_ = self._db()
        tr = lambda key: {'rtl_flap': 'flap {} x{}', 'rtl_src_flap': 'auto flap'}.get(key, key)  # noqa: E731
        lines = locks_model.link_lines(build([], None, db), A, tr)
        self.assertTrue(lines[0].startswith(f'flap {A} x4 – auto flap'), lines)
        self.assertEqual(locks_model.link_codes(build([], None, db), A), 'Fx4')

    def test_strings_in_eleven_languages(self):
        from cfg.string_tab import STR_TABLE
        for key in ('rt_flap_title', 'rt_flap_sw_on', 'rt_flap_off', 'rt_flap_none', 'rt_flap_damped', 'rtl_flap',
                    'rtl_src_flap') + tuple(f'rt_flap_lim_{k}' for k in FLAP_DAMP_LIMITS):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(STR_TABLE[key]), key)


class TestCliCommand(unittest.TestCase):
    def test_flap_damp_switch_needs_sysop(self):
        from cli.cli_commands.cli_cmd_routing import CliCmdRouting as owner
        engine = SimpleNamespace(admin=mock.Mock(), flap_damp=_damp()[0])
        obj = owner.__new__(owner)
        obj._logTag, obj._to_call_str = '', 'MD5SYS'
        obj.SYSOP_REQUIRED = 'sysop only\r'
        with mock.patch.object(owner, '_is_sysop', return_value=False):
            self.assertEqual(obj._flap_damp(engine, ['ON']), 'sysop only\r')
        engine.admin.flap_damp_set.assert_not_called()
        with mock.patch.object(owner, '_is_sysop', return_value=True):
            self.assertIn('Flap damping on', obj._flap_damp(engine, ['ON']))
        engine.admin.flap_damp_set.assert_called_once_with(on=True)
        self.assertIn('No damped links', obj._flap_damp(engine, []))
        self.assertIn('Syntax', obj._flap_damp(engine, ['MAYBE']))


class TestEngineWiring(unittest.TestCase):
    """link_up / link_down events of the engine feed the damping; reload configures it; snapshot part check['flap']"""

    def setUp(self):
        from tests import test_routing_sim as sim
        sim.WIRE.clear()
        sim.ENGINES.clear()
        self.sim = sim
        self.a = sim.make_engine('MD1AAA', 'AAA', [('MD2BBB', INP)])
        self.b = sim.make_engine('MD2BBB', 'BBB', [('MD1AAA', INP)])
        self.addCleanup(sim.WIRE.clear)
        self.addCleanup(sim.ENGINES.clear)

    def _wobble(self, times):
        clock = [1000.0]
        with mock.patch('core.routing.flap_damp.time.time', side_effect=lambda: clock[0]):
            for _ in range(times):
                ca, _cb = self.sim.link(self.a, self.b)
                self.sim.pump()
                clock[0] += 30
                self.a._handle(('link_down', ca))
                clock[0] += 30
            self.sim.link(self.a, self.b)
            self.sim.pump()

    def test_events_and_snapshot(self):
        self.assertIs(self.a.db.flap_damp, self.a.flap_damp)
        self.assertFalse(self.a.flap_damp.cfg['on'])
        self._wobble(3)
        peer = self.a.db.find_peer('MD2BBB', 0)
        self.assertEqual(self.a.flap_damp.factor(peer), 1)             # counter-check: off by default
        self.a.flap_damp.configure(dict(on=True))
        self._wobble(3)
        self.assertEqual(self.a.flap_damp.factor(peer), 4)
        snap = self.a.build_snapshot(('check',))
        self.assertEqual(snap['check']['flap']['rows'][0]['call'], 'MD2BBB')
        with mock.patch('core.routing.flap_damp.time.time', return_value=1400.0):
            self.a._flap_damp_tick()
        self.assertEqual(peer.snapshot()['flap_factor'], 4)

    def test_reload_reads_the_config(self):
        cfg = normalize_routing_cfg(getNew_routing_cfg())
        cfg['flap_damp']['on'] = True
        cfg['flap_damp']['factor'] = 8
        self.a.flap_damp.configure(cfg['flap_damp'])
        self.assertEqual(self.a.flap_damp.cfg['factor'], 8)
        import inspect
        from core.routing import engine
        self.assertIn("self.flap_damp.configure(routing.get('flap_damp', {}))", inspect.getsource(engine))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestGuiFit(unittest.TestCase):
    """frame 'Flap damping' in tab Check: not cut at 1280x720 / 1536x810, all languages, +10 % fonts"""

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def _misfits(self):
        import tkinter as tk
        from tkinter import ttk
        from gui.routing.tab_check import CheckTab
        snap = {'check': {'flap': {'cfg': dict(getNew_flap_damp_cfg(), on=True),
                                   'rows': [dict(call='MD2ABC-12', port=1, factor=16, since=0, next=0, flaps=5)] * 7}}}
        out = []
        for lang in range(11):
            with mock.patch('gui.routing.tab_check.POPT_CFG.get_guiCFG_language', return_value=lang):
                for width, height in ((1280, 720), (1536, 810)):
                    top = tk.Toplevel(self.root)
                    top.geometry(f'{width}x{height}+0+0')
                    areas = ttk.Notebook(top)
                    areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                    sub = ttk.Notebook(areas)
                    areas.add(sub, text='Area')
                    tab = CheckTab(sub, mock.MagicMock())
                    sub.add(tab, text='Tab')
                    tab.update_snapshot(snap)
                    for _ in range(3):
                        top.update()
                    frame = tab._flap_state.master
                    fx, fy = frame.winfo_rootx(), frame.winfo_rooty()
                    tx, ty = tab.winfo_rootx(), tab.winfo_rooty()
                    if fx < tx or fy < ty or fx + frame.winfo_width() > tx + tab.winfo_width() \
                            or fy + frame.winfo_height() > ty + tab.winfo_height():
                        out.append((lang, width, 'frame outside'))
                    for child in frame.winfo_children():
                        if child.winfo_width() < child.winfo_reqwidth() or child.winfo_height() < child.winfo_reqheight() \
                                or child.winfo_x() + child.winfo_width() > frame.winfo_width():
                            out.append((lang, width, str(child)))
                    top.destroy()
        return out

    def test_fits(self):
        self.assertEqual(self._misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self._misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
