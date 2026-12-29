"""
Audit B15 (R82, sketch F5, doc/protokolle/ROUTING_STABILITAET.md 7.6): the PN to the own sysop.

- off by default; with sysop_pn on: one event at an automatic demotion or quarantine, mode active only;
- at most one per neighbour call and day, across both causes and ports; a quarantine before the PN went out names
  the stronger state; nothing for trusted / L / internal, for the quarantine by hand, at a release;
- the neighbour call from the net is normalized; a broken one gives no PN (CORE>PRP-22);
- send(): queue_system_pn(sysop_call(), topic, text); no BBS / no sysop / refused / an error: nothing, no exception;
- the text in all 11 languages, lines of at most 79 characters; the engine minute task hands the events on;
- net_admin and the GUI: sysop_pn off is no step-up (SECURITY>PRP-107), the net audit names it.
Calls made up: MD6NBC / MD2NBA neighbours, MD9SYS the sysop.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from cfg.constant import LANG_IND
from core.routing import stab_pn
from core.routing import stability as st
from core.routing.config import getNew_stability_cfg, normalize_stability_cfg
from core.routing.constants import INP, LOCAL
from core.routing.routing_db import Peer


def _peer(call, **kw):
    return Peer(dict(dict(call=call, port_id=kw.pop('port_id', 0), typ=INP), **kw))


class Bbs:
    def __init__(self, sysop='MD9SYS', ok=True):
        self.sysop, self.ok, self.sent = sysop, ok, []

    def sysop_call(self):
        return self.sysop

    def queue_system_pn(self, call, topic, text):
        self.sent.append((call, topic, text))
        return self.ok


class Base(unittest.TestCase):
    def setUp(self):
        self.now = 3600 * 1000 + 5

    def stab(self, **kw):
        s = st.Stability(clock=lambda: self.now)
        s.configure(dict(dict(mode='active', sysop_pn=True, demote_hits=5, demote_factor=2, quarantine=True,
                              quarantine_hits=10), **kw))
        return s

    @staticmethod
    def hits(s, peer, n):
        for _ in range(n):
            s._add(peer, 'p3')


class TestConfig(unittest.TestCase):
    def test_off_by_default(self):
        self.assertIs(getNew_stability_cfg()['sysop_pn'], False)
        self.assertIs(normalize_stability_cfg({'sysop_pn': 1})['sysop_pn'], False)
        self.assertIs(normalize_stability_cfg({'sysop_pn': True})['sysop_pn'], True)

    def test_param_doc(self):
        from core.routing import param_doc as D
        self.assertIn('stability.sysop_pn', D.DOC)


class TestEvents(Base):
    def test_one_per_call_and_day(self):
        s, p = self.stab(), _peer('MD6NBC')
        self.hits(s, p, 5)
        events = s.take_pn()
        self.assertEqual([(e['call'], e['cause'], e['hits'], e['threshold']) for e in events],
                         [('MD6NBC', 'demoted', 5, 5)])
        self.hits(s, p, 5)                              # quarantine the same day: no second PN
        self.assertEqual(s.take_pn(), [])
        self.hits(s, _peer('MD6NBC', port_id=3), 20)    # another port: the same call
        self.assertEqual(s.take_pn(), [])
        self.now += st.PN_DAY_S + 3600
        s._demoted.clear()
        s._quar.clear()
        self.hits(s, p, 5)
        self.assertEqual(len(s.take_pn()), 1, 'the next day')

    def test_stronger_state_while_waiting(self):
        s, p = self.stab(), _peer('MD6NBC')
        self.hits(s, p, 10)                             # demoted at 5, quarantine at 10, before the minute task
        events = s.take_pn()
        self.assertEqual([(e['cause'], e['threshold']) for e in events], [('quarantine', 10)])

    def test_nothing(self):
        cases = ((dict(sysop_pn=False), _peer('MD6NBC')), (dict(mode='observe'), _peer('MD6NBC')),
                 (dict(trusted=['MD6NBC']), _peer('MD6NBC')), ({}, _peer('MD6NBC', typ=LOCAL)),
                 ({}, _peer('MD6NBC', internal=True)))
        for kw, p in cases:
            s = self.stab(**kw)
            self.hits(s, p, 20)
            self.assertEqual(s.take_pn(), [], (kw, p.cfg))

    def test_by_hand_and_release_give_nothing(self):
        s = self.stab(quarantine_calls=['MD2NBA'], demote_factor=1, quarantine=False)
        self.assertTrue(s.quarantined(_peer('MD2NBA')))
        self.assertEqual(s.take_pn(), [])
        s = self.stab(release_quiet=1)
        p = _peer('MD6NBC')
        self.hits(s, p, 5)
        s.take_pn()
        self.now += 120
        s.minute()
        self.assertEqual(s.take_pn(), [], 'a release')

    def test_switch_off_drops_waiting(self):
        s = self.stab()
        self.hits(s, _peer('MD6NBC'), 5)
        s.configure(dict(mode='active', sysop_pn=False, demote_hits=5))
        self.assertEqual(s.take_pn(), [])

    def test_broken_call_no_pn(self):
        """ CORE>PRP-22 SOLL 1: control characters, 20 characters, a lone '-' give no PN """
        for call in ('MD6\rNBC', 'MD6NBC\x1b[2J', 'A' * 20, '-', 'MD6-', ''):
            s = self.stab()
            s._note_pn((call, 0), 'demoted', 5, 5)     # one throttled INFO (not asserted: once a minute)
            self.assertEqual(s.take_pn(), [], repr(call))
        self.assertEqual(st.Stability.pn_call(' md6nbc-15 '), 'MD6NBC-15')

    def test_wait_max(self):
        s = self.stab()
        for i in range(st.PN_WAIT_MAX + 5):
            s._note_pn((f'MD{i % 10}A{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}', 0), 'demoted', 5, 5)
        self.assertEqual(len(s.take_pn()), st.PN_WAIT_MAX)


class TestText(unittest.TestCase):
    EVENTS = (dict(call='MD6NBC-15', port=3, cause='demoted', hits=25, threshold=20, quiet=60),
              dict(call='MD6NBC-15', port=3, cause='quarantine', hits=45, threshold=40, quiet=1440))

    def test_all_languages(self):
        for lang in range(len(LANG_IND)):
            for event in self.EVENTS:
                topic, text = stab_pn.message(event, lang)
                want = 'QUARANTINE' if event['cause'] == 'quarantine' else 'DEMOTED'
                self.assertEqual(topic, f'ROUTING: MD6NBC-15 {want}')
                topic.encode('latin-1')
                self.assertTrue(all(len(line) <= 79 for line in text.split('\n')), (lang, text))
                self.assertIn('MD6NBC-15', text)
                self.assertIn(str(event['hits']), text)
                self.assertIn('STAB', text)
                self.assertNotIn('{', text)
        _t, dem = stab_pn.message(self.EVENTS[0], 1)
        self.assertIn('no further PN', dem, 'CORE>PRP-22 KANN')
        _t, quar = stab_pn.message(self.EVENTS[1], 1)
        self.assertNotIn('no further PN', quar)


class TestSend(unittest.TestCase):
    EVENT = dict(call='MD6NBC', port=0, cause='demoted', hits=5, threshold=5, quiet=60)

    def popt(self, bbs):
        return mock.Mock(get_bbs=mock.Mock(return_value=bbs))

    def test_sent(self):
        bbs = Bbs()
        self.assertEqual(stab_pn.send(self.popt(bbs), [self.EVENT], lang=0), 1)
        self.assertEqual(bbs.sent[0][:2], ('MD9SYS', 'ROUTING: MD6NBC DEMOTED'))

    def test_nothing_no_exception(self):
        broken = mock.Mock(get_bbs=mock.Mock(side_effect=RuntimeError('x')))
        for popt in (None, self.popt(None), self.popt(Bbs(sysop='')), broken):
            self.assertEqual(stab_pn.send(popt, [self.EVENT], lang=1), 0)
        bbs = Bbs(ok=False)
        self.assertEqual(stab_pn.send(self.popt(bbs), [self.EVENT], lang=1), 0, 'refused (queue full)')
        bad = mock.Mock(sysop_call=mock.Mock(return_value='MD9SYS'),
                        queue_system_pn=mock.Mock(side_effect=OSError('db')))
        self.assertEqual(stab_pn.send(self.popt(bad), [self.EVENT], lang=1), 0)

    def test_engine_minute_task(self):
        from core.routing.engine import RoutingEngine
        bbs = Bbs()
        eng = RoutingEngine(popt_handler=None)
        eng.popt = self.popt(bbs)
        eng.stability.configure(dict(mode='active', sysop_pn=True, demote_hits=5))
        with mock.patch.object(stab_pn, 'station_lang', return_value=1):
            for _ in range(5):
                eng.stability._add(_peer('MD6NBC'), 'p3')
            eng._stab_pn()
            eng._stab_pn()
        self.assertEqual([t for _c, t, _x in bbs.sent], ['ROUTING: MD6NBC DEMOTED'])


class TestRights(unittest.TestCase):
    """ SECURITY>PRP-107 (user 29.12.: no new step-up rules): sysop_pn off is no step-up and no question of the
    page, it stays a known key (else fail-closed wider as unknown); the net audit of the command names it """
    def test_off_is_no_step_up(self):
        from core.ui_port.net_admin import _stability_wider
        from gui.routing import stab_model as sm
        a, b = normalize_stability_cfg({'sysop_pn': True}), normalize_stability_cfg({})
        self.assertEqual((_stability_wider(a, b), _stability_wider(b, a)), ([], []))
        self.assertEqual((sm.weaker(a, b), sm.weaker(b, a)), ([], []))

    def test_config_apply_off_without_step_up(self):
        import copy
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        import core.ui_port  # noqa: F401  (registers everything)
        from core.ui_port import areas, net_admin
        from core.ui_port.commands import COMMANDS
        from test_routing_failclosed_core162 import base
        areas.load()
        stored = base()
        stored['stability'] = dict(normalize_stability_cfg({}), sysop_pn=True)
        draft = copy.deepcopy(stored)
        draft['stability']['sysop_pn'] = False
        args, entry, rec = {'draft': draft, 'base': None}, COMMANDS['routing.config_apply'], NS(account='MD5ADM')
        with patch.object(net_admin, '_stored', new=lambda area: copy.deepcopy(stored) if area == 'routing'
                          else {}), patch.object(net_admin, 'remote_system_on', return_value=False):
            self.assertEqual((net_admin.refusal(entry, 'net', 'admin', args, rec),
                              net_admin.step_up_need(entry, args, rec)), ('', ''))

    def test_the_net_audit_names_the_key(self):
        from core.ui_port.commands import _audit_args
        line = repr(_audit_args('routing.config_apply', {'draft': {'stability': {'sysop_pn': False}}, 'base': None}))
        self.assertIn('sysop_pn', line)


if __name__ == '__main__':
    unittest.main()
