"""
Audit B15 (R82, sketch M5 stage 3, doc/protokolle/ROUTING_STABILITAET.md 7.3): quarantine of a neighbour.

- config: quarantine off by default, quarantine_hits 40 (1..10000), quarantine_calls normalized like trusted;
- automatic only with the switch on and mode 'active', never trusted / L / L+ / internal; by hand in any mode
  but 'off', never an internal link;
- choice: the neighbour's ways count only without another way (factor QUARANTINE_FACTOR);
- export: what it reports is never reported on - INP3 withdrawn once with 0, NODES broadcast left out (NODES knows
  no withdrawal: it ages out at the neighbour), FlexNet reported 0 once (CORE>PRP-20 SOLL 1);
- release after release_quiet quiet minutes, one WARNING in (once per neighbour and hour), one INFO out; the switch
  off ends it at once; a restart (new Stability) starts anew, only quarantine_calls stays (SOLL 2);
- net_admin: switch off, a call taken out of quarantine_calls, quarantine_hits up are wider (step-up);
- STAB shows the state 'quarantine'.
Calls made up: MD1NOD own node, MD2NBA/MD3NBB/MD6NBC neighbours, MD4DST.. destinations; AAA/BBB/CCC the sim.
"""
import cli  # noqa: F401  (import order)
import logging
import unittest

from cfg.logger_config import logger as popt_logger
from core.routing import stability as st
from core.routing.config import getNew_stability_cfg, normalize_stability_cfg
from core.routing.constants import FLEXNET, HORIZON, HOST_MASK, INP, LOCAL, THENET
from core.routing.routing_db import Peer
from tests.test_proto_routing_stability_cd_tw import LINK, OFF_C, A, Base, p3_hits, tick
from tests.test_routing_sim import RoutingSimBase


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_stability_cfg()
        self.assertIs(cfg['quarantine'], False)
        self.assertEqual(cfg['quarantine_hits'], 40)
        self.assertEqual(cfg['quarantine_calls'], [])
        self.assertEqual(normalize_stability_cfg({}), cfg)

    def test_normalize(self):
        cfg = normalize_stability_cfg({'quarantine': 1, 'quarantine_hits': 0,
                                       'quarantine_calls': [' md6nbc ', 'MD6NBC', 7, '', 'X' * 10]})
        self.assertIs(cfg['quarantine'], False, 'only True switches it on')
        self.assertEqual(cfg['quarantine_hits'], 40, 'out of range: default')
        self.assertEqual(cfg['quarantine_calls'], ['MD6NBC'])
        cfg = normalize_stability_cfg({'quarantine': True, 'quarantine_hits': 10000, 'quarantine_calls': 'MD6NBC'})
        self.assertEqual((cfg['quarantine'], cfg['quarantine_hits'], cfg['quarantine_calls']), (True, 10000, []))
        cfg = normalize_stability_cfg({'quarantine_calls': [f'MD{i}AAA' for i in range(150)]})
        self.assertEqual(len(cfg['quarantine_calls']), 100)

    def test_param_doc_and_schema(self):
        from cfg.schema.routing import _TYPES as SCHEMA
        from core.routing import param_doc as D
        for key in ('stability.quarantine', 'stability.quarantine_hits', 'stability.quarantine_calls'):
            self.assertIn(key, D.DOC, key)
        self.assertEqual(D.value_range('stability.quarantine_hits'), (1, 10000))
        self.assertIn('stability.quarantine_calls', SCHEMA)


def _peer(call, **kw):
    return Peer(dict(dict(call=call, port_id=0, typ=INP), **kw))


class TestUnit(unittest.TestCase):
    def stab(self, **kw):
        s = st.Stability(clock=lambda: self.now)
        s.configure(dict(dict(mode='active', quarantine=True, quarantine_hits=5, demote_factor=1), **kw))
        return s

    def setUp(self):
        self.now = 3600 * 1000 + 5

    def hits(self, s, peer, n):
        for _ in range(n):
            s._add(peer, 'p3')

    def test_auto_in_and_out(self):
        s, p = self.stab(release_quiet=2), _peer('MD6NBC')
        self.hits(s, p, 4)
        self.assertFalse(s.quarantined(p))
        with self.assertLogs(popt_logger, level='INFO') as cm:
            self.hits(s, p, 3)
            self.assertTrue(s.quarantined(p))
            self.assertEqual(s.factor(p), st.QUARANTINE_FACTOR)
            self.now += 60
            s.minute()
            self.assertTrue(s.quarantined(p), 'not before release_quiet')
            self.now += 60
            s.minute()
        self.assertFalse(s.quarantined(p))
        warn = [r for r in cm.records if r.levelno == logging.WARNING and 'quarantine' in r.getMessage()]
        info = [r for r in cm.records if r.levelno == logging.INFO and 'out of quarantine' in r.getMessage()]
        self.assertEqual((len(warn), len(info)), (1, 1), 'one WARNING in, one INFO out')

    def test_auto_needs_switch_and_active(self):
        for kw in (dict(quarantine=False), dict(mode='observe')):
            s, p = self.stab(**kw), _peer('MD6NBC')
            self.hits(s, p, 20)
            self.assertFalse(s.quarantined(p), kw)

    def test_auto_never_trusted_local_internal(self):
        for p, kw in ((_peer('MD6NBC'), dict(trusted=['MD6NBC'])), (_peer('MD6NBC', typ=LOCAL), {}),
                      (_peer('MD6NBC', internal=True), {})):
            s = self.stab(**kw)
            self.hits(s, p, 20)
            self.assertFalse(s.quarantined(p), p.cfg)

    def test_by_hand(self):
        p = _peer('MD6NBC')
        for mode, want in (('observe', True), ('active', True), ('off', False)):
            s = self.stab(mode=mode, quarantine=False, quarantine_calls=['MD6NBC'])
            self.assertEqual(s.quarantined(p), want, mode)
        s = self.stab(quarantine_calls=['MD6NBC'])
        self.assertFalse(s.quarantined(_peer('MD6NBC', internal=True)), 'never an internal link')

    def test_switch_off_ends_at_once(self):
        s, p = self.stab(), _peer('MD6NBC')
        self.hits(s, p, 5)
        self.assertTrue(s.quarantined(p))
        s.configure(dict(mode='active', quarantine=False, quarantine_hits=5))
        self.assertFalse(s.quarantined(p))
        s.configure(dict(mode='active', quarantine=True, quarantine_hits=5))
        self.assertFalse(s.quarantined(p), 'not back by itself')

    def test_warning_once_per_hour(self):
        s, p = self.stab(release_quiet=1), _peer('MD6NBC')
        with self.assertLogs(popt_logger, level='INFO') as cm:
            self.hits(s, p, 5)
            self.now += 120
            s.minute()                      # out of quarantine
            self.assertFalse(s.quarantined(p))
            self.hits(s, p, 1)              # the same hour: in again, no second WARNING
            self.assertTrue(s.quarantined(p))
            self.now += 3600
            s.minute()                      # out again
            self.hits(s, p, 5)              # the next hour: a WARNING again
        warn = [r for r in cm.records if r.levelno == logging.WARNING and 'in quarantine' in r.getMessage()]
        self.assertEqual(len(warn), 2)

    def test_restart_starts_anew(self):
        cfg = dict(mode='active', quarantine=True, quarantine_hits=5, quarantine_calls=['MD2NBA'])
        s, p, q = self.stab(**cfg), _peer('MD6NBC'), _peer('MD2NBA')
        self.hits(s, p, 5)
        self.assertTrue(s.quarantined(p))
        s2 = st.Stability(clock=lambda: self.now)       # a restart of PoPT: the same config, a new instance
        s2.configure(dict(cfg))
        self.assertFalse(s2.quarantined(p), 'automatic: in memory only')
        self.assertTrue(s2.quarantined(q), 'by hand: from the config')

    def test_mark_and_snapshot(self):
        s, p, q = self.stab(quarantine_calls=['MD2NBA']), _peer('MD6NBC'), _peer('MD2NBA')
        self.hits(s, p, 5)
        s._add(q, 'flood')
        s.mark((p, q))
        self.assertEqual((p.stab_quarantine, q.stab_quarantine), (True, True))
        snap = s.snapshot()
        self.assertTrue(snap['nbr']['MD6NBC|0']['quarantined'])
        self.assertTrue(snap['nbr']['MD2NBA|0']['quarantined'], 'by hand')
        self.assertEqual(set(snap), {'mode', 'nbr', 'held', 'demoted'}, 'the keys of 9.1 unchanged')

    def test_error_is_not_quarantine(self):
        s = self.stab(quarantine_calls=['MD6NBC'])
        self.assertFalse(s.quarantined(object()), 'principle 4')

    def test_export_blocked(self):
        to, best = _peer('MD2NBA'), _peer('MD6NBC')
        self.assertFalse(to.export_blocked(best, 'MD4DST'))
        best.stab_quarantine = True
        self.assertTrue(to.export_blocked(best, 'MD4DST'))
        self.assertTrue(to.export_blocked(best, 'MD6NBC'), 'its own call too')
        self.assertFalse(_peer('MD1INT', internal=True).export_blocked(best, 'MD4DST'), 'internal links see all')


class TestChoice(Base):
    """ in the replay engine: the ways over a neighbour in quarantine count only without another way """
    def setUp(self):
        super().setUp()
        self.cfg(quarantine=True, quarantine_hits=20, release_quiet=60)
        self.rep('MD6NBC', 'MD4DST', 300)
        self.rep('MD2NBA', 'MD4DST', 5000)
        self.rep('MD6NBC', 'MD5DST', 300)                  # MD5DST: only over MD6NBC
        self.assertEqual(self.best(), 'MD6NBC')

    def test_quarantine_only_where_another_way(self):
        p3_hits(self.rp, 'MD6NBC', 20)
        self.assertEqual(self.best(), 'MD2NBA', 'far worse, but another way')
        q, p = self.rp.e.db.find_best('MD5DST')
        self.assertEqual(p.call, 'MD6NBC', 'the only way stays')
        self.assertTrue(0 < q < HORIZON)

    def test_below_threshold(self):
        p3_hits(self.rp, 'MD6NBC', 19)
        self.assertEqual(self.best(), 'MD6NBC')

    def test_off_by_default(self):
        A.configure(self.rp.e, **dict(OFF_C, mode='active'))
        p3_hits(self.rp, 'MD6NBC', 40)
        self.assertEqual(self.best(), 'MD6NBC')

    def test_release(self):
        p3_hits(self.rp, 'MD6NBC', 20)
        for _ in range(61):
            self.clock += 60
            tick(self.rp)
        self.assertEqual(self.best(), 'MD6NBC', 'released')

    def test_loss_switches_at_once(self):
        p3_hits(self.rp, 'MD6NBC', 20)
        self.lose('MD2NBA')
        self.assertEqual(self.best(), 'MD6NBC', 'principle 2')
        self.assertEqual(LINK, self.rp.peer('MD6NBC').quality)


class _SimQuarantine:
    """ AAA - BBB - CCC: BBB puts CCC into quarantine by hand; AAA must not learn CCC over BBB """
    def quarantine(self, calls):
        self.b.stability.configure(dict(getNew_stability_cfg(), mode='observe', quarantine_calls=calls))
        self.b.stability.mark(self.b.db.peers)

    def test_not_reported_on(self):
        self.quarantine(['CCC'])
        self.advance(40)
        self.assertIsNotNone(self.b.db.iscall('CCC', HOST_MASK)[1], 'BBB itself still uses its only way')
        self.assertIsNone(self.a.db.iscall('CCC', HOST_MASK)[1])
        self.assertIsNotNone(self.a.db.iscall('BBB', HOST_MASK)[1])

    def test_counter_check_without_quarantine(self):
        self.quarantine([])
        self.advance(40)
        self.assertIsNotNone(self.a.db.iscall('CCC', HOST_MASK)[1])

    def test_withdrawn_after_report(self):
        self.quarantine([])
        self.advance(40)
        self.assertIsNotNone(self.a.db.iscall('CCC', HOST_MASK)[1])
        self.quarantine(['CCC'])
        self.advance(400)
        self.assertIsNone(self.a.db.iscall('CCC', HOST_MASK)[1], 'withdrawn once')


class TestSimInp(_SimQuarantine, RoutingSimBase):
    typ_ab = INP
    typ_bc = INP

    def test_withdrawn_with_zero(self):
        """ INP3: a way already reported is withdrawn once with quality 0 """
        self.quarantine([])
        self.advance(40)
        self.quarantine(['CCC'])
        self.advance(40)
        entry = self.b.db.find_peer('AAA').route('CCC')
        self.assertEqual(entry.reported_quality, 0, 'reported 0 to AAA')


class TestSimNodes(RoutingSimBase):
    """ NODES broadcast (THENETMOD bake to N- neighbours): the entry is left out, not sent with quality 0 - NODES
    knows no withdrawal, the way ages out at the neighbour """
    typ_ab = THENET
    typ_bc = THENET
    quarantine = _SimQuarantine.quarantine

    def setUp(self):
        super().setUp()
        self.sent = []
        send = self.b.send_nodes_ui

        def spy(peer, frame, *a, **k):
            if peer.call == 'AAA':
                self.sent.append(bytes(frame))
            return send(peer, frame, *a, **k)
        self.b.send_nodes_ui = spy

    def nodes_to_a(self):
        from ax25.ax25_netrom import codec
        out = []
        for frame in self.sent:
            try:
                out += [e['dest_call'] for e in codec.decode_nodes_broadcast(frame)['node_entries']]
            except Exception:       # noqa: BLE001  not a NODES frame
                continue
        return out

    def run_net(self):
        self.advance(25)
        self.advance_minutes(3)

    def test_counter_check_nodes(self):
        self.quarantine([])
        self.run_net()
        self.assertIn('CCC', self.nodes_to_a())
        self.assertIsNotNone(self.a.db.iscall('CCC')[1])

    def test_left_out(self):
        self.quarantine([])
        self.run_net()
        self.quarantine(['CCC'])
        self.sent.clear()
        self.advance_minutes(3)
        self.assertTrue(self.sent, 'BBB sent NODES to AAA')
        self.assertNotIn('CCC', self.nodes_to_a(), 'left out, not sent with quality 0')


class TestSimFlexNet(_SimQuarantine, RoutingSimBase):
    typ_ab = FLEXNET
    typ_bc = FLEXNET


class TestNetAdmin(unittest.TestCase):
    def wider(self, a, b):
        from core.ui_port.net_admin import _stability_wider
        return _stability_wider(normalize_stability_cfg(a), normalize_stability_cfg(b))

    def test_wider(self):
        self.assertIn('stability.quarantine', self.wider({'quarantine': True}, {}))
        self.assertNotIn('stability.quarantine', self.wider({}, {'quarantine': True}))
        self.assertIn('stability.quarantine_calls',
                      self.wider({'quarantine_calls': ['MD6NBC']}, {'quarantine_calls': []}))
        self.assertEqual(self.wider({}, {'quarantine_calls': ['MD6NBC']}), [], 'a call added is narrower')
        self.assertIn('stability.quarantine_hits', self.wider({}, {'quarantine_hits': 41}))
        self.assertEqual(self.wider({}, {'quarantine_hits': 39}), [])

    def test_gui_dialog_asks_where_the_core_asks(self):
        from core.ui_port.net_admin import routing_widened
        from gui.routing import stab_model as sm
        cases = (({'quarantine': True}, {}), ({}, {'quarantine': True}), ({'quarantine_calls': ['MD6NBC']}, {}),
                 ({}, {'quarantine_calls': ['MD6NBC']}), ({}, {'quarantine_hits': 41}), ({}, {'quarantine_hits': 39}))
        for old, new in cases:
            a, b = getNew_stability_cfg(), getNew_stability_cfg()
            a.update(old)
            b.update(new)
            core = sorted(k.split('.', 1)[1] for k in routing_widened({'stability': a}, {'stability': b})
                          if k.startswith('stability.'))
            self.assertEqual(core, sorted(sm.weaker(a, b)), (old, new))


class TestStabReport(unittest.TestCase):
    def test_state(self):
        from core.routing import stab_report
        snap = {'mode': 'active', 'nbr': {'MD6NBC|0': {'p3': 40, 'demoted': True, 'quarantined': True},
                                          'MD2NBA|0': {'p3': 20, 'demoted': True}}}
        rows = stab_report.neighbours(snap)
        self.assertEqual([(r[0], r[3]) for r in rows], [('MD6NBC', 'quarantine'), ('MD2NBA', 'demoted')])
        text = stab_report.report('NOD:MD1NOD', ['MD6NBC'], [], snap)
        self.assertIn('in quarantine', text)
        self.assertTrue(all(len(line) <= 79 for line in text.split('\r')))


if __name__ == '__main__':
    unittest.main()
