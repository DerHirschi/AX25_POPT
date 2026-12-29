"""
KOORDINATION>CORE-162 3 / SECURITY>CORE-131 SOLL: the routing area from the net is fail-closed beyond routing.ip -
net_admin.routing_widened compares old and new normalized (config.normalize_routing_cfg: a key left out is its
default) and names what opens; such a cfg.set needs the step-up 'switch' (notice and audit as N172).

Guard: every key of getNew_routing_cfg and of its sub-areas is classed in a list of net_admin. Counter check: on
4bff4f848 routing_widened looks at routing.ip only (every 'wider' case outside ip fails). Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing import config as rcfg
from core.ui_port import net_admin as na


def base() -> dict:
    r = rcfg.getNew_routing_cfg()
    link = dict(rcfg.getNew_link_cfg(), call='MD2XXX', port_id=1, typ='N', enabled=True, info='old')
    r.update(enabled=False, node_call='MD1NOD', alias='NOD', links=[link],
             local=[dict(call='MD3XXX', alias='LOC', typ='L', hidden=False, enabled=True)])
    r['auto'].update(ports={1: 1}, max_km=50, enabled=False, unknown=False, lock_export=True)
    r['check']['blocked'] = [['MD4XXX', 'MD2XXX']]
    r['axip_share']['allow'] = ['192.0.2.1:10093']
    r['stability'].update(mode='active', trusted=['MD5XXX'])
    r['debug'].update(frames=False, anonymize=True, categories=[], frame_calls=[])
    r['bridge'] = {src: {dst: False for dst in tgt} for src, tgt in r['bridge'].items()}
    r['route_quality'] = {'MD3XXX': 100}
    return rcfg.normalize_routing_cfg(r)


class Guard(unittest.TestCase):
    def test_every_key_is_classed(self):
        known = set(na.ROUTING_HARMLESS) | set(na.ROUTING_ANY) | set(na.ROUTING_RULES)
        self.assertEqual(sorted(set(rcfg.getNew_routing_cfg()) - known), [])

    def test_every_sub_key_is_classed(self):
        """ a new key of a sub-area counts as wider (fail-closed) until it is put in a list - say what it is """
        known = {
            'auto': set(na.AUTO_ON + na.AUTO_OFF + na.AUTO_UP + na.AUTO_HARMLESS + ('max_km', 'ports'))
            | set(rcfg.AUTO_LIMITS),
            'check': set(rcfg.CHECK_LIMITS) | set(rcfg.CHECK_SWITCHES) | set(na.CHECK_HARMLESS) | {'blocked'},
            'axip_share': set(rcfg.AXIP_SHARE_LIMITS) | set(rcfg.AXIP_SHARE_SWITCHES) | {'allow'},
            'stability': set(rcfg.STABILITY_LIMITS) | {'trusted', 'mode', 'quarantine', 'quarantine_calls',
                                                       'sysop_pn'},     # B15
            'debug': set(na.DEBUG_ON + na.DEBUG_OFF + na.DEBUG_LISTS + na.DEBUG_HARMLESS),
            'reach': set(rcfg.REACH_LIMITS) | {'mode', 'auto_mode', 'ports', 'exempt', 'probe'},
        }
        for sub, keys in known.items():
            with self.subTest(sub):
                self.assertEqual(sorted(set(rcfg.getNew_routing_cfg()[sub]) - keys), [])
        new = copy.deepcopy(base())
        new['auto']['future_x'] = 1                 # the core's normalizing drops it: it opens nothing
        self.assertEqual(na.routing_widened(base(), new), [])


class Wider(unittest.TestCase):
    def widened(self, change):
        old = base()
        new = copy.deepcopy(old)
        change(new)
        return na.routing_widened(old, new), na.routing_widened(new, old)

    def test_wider_and_back(self):
        link = lambda r: r['links'][0]          # noqa: E731
        cases = (
            ('node on', lambda r: r.update(enabled=True), ['enabled'], []),
            ('node call', lambda r: r.update(node_call='MD6NOD'), ['node_call'], ['node_call']),
            ('alias', lambda r: r.update(alias='NEU'), ['alias'], ['alias']),
            ('autoipr', lambda r: r['params'].update(autoipr=1), ['params.autoipr'], ['params.autoipr']),
            ('timing param', lambda r: r['params'].update(broadcast=31), [], []),
            ('link new', lambda r: r['links'].append(dict(link(r), call='MD7XXX')), ['links.MD7XXX'], []),
            ('link AXIP', lambda r: link(r).update(axip_ip='192.0.2.9', axip_port=10093), ['links.MD2XXX'],
             ['links.MD2XXX']),
            ('link filter off', lambda r: link(r).update(export_self_only=False, no_transit_with=[]), [], []),
            ('link text', lambda r: link(r).update(info='new'), [], []),
            ('link off', lambda r: link(r).update(enabled=False), [], ['links.MD2XXX']),
            ('local new', lambda r: r['local'].append(dict(r['local'][0], call='MD8XXX')), ['local.MD8XXX'], []),
            ('bridge export', lambda r: r['bridge'][next(iter(r['bridge']))].update(
                {next(iter(r['bridge'][next(iter(r['bridge']))])): True}), None, []),
            ('check lock removed', lambda r: r['check'].update(blocked=[]), ['check.blocked'], []),
            ('check switch', lambda r: r['check'].update(effect=True), ['check.effect'], ['check.effect']),
            ('check timing', lambda r: r['check'].update(min_gap=120), [], []),
            ('auto on', lambda r: r['auto'].update(enabled=True), ['auto.enabled'], []),
            ('auto unknown', lambda r: r['auto'].update(unknown=True), ['auto.unknown'], []),
            ('auto lock off', lambda r: r['auto'].update(lock_export=False), ['auto.lock_export'], []),
            ('auto more links', lambda r: r['auto'].update(max_links=20), ['auto.max_links'], []),
            ('auto no distance limit', lambda r: r['auto'].update(max_km=0), ['auto.max_km'], []),
            ('auto farther', lambda r: r['auto'].update(max_km=500), ['auto.max_km'], []),
            ('auto port mode up', lambda r: r['auto']['ports'].update({1: 3}), ['auto.ports.1'], []),
            ('auto new port', lambda r: r['auto']['ports'].update({2: 1}), ['auto.ports.2'], []),
            ('share allow', lambda r: r['axip_share']['allow'].append('192.0.2.2:10094'), ['axip_share.allow'],
             []),
            ('share lock', lambda r: r['axip_share'].update(lock=False), ['axip_share.lock'], ['axip_share.lock']),
            ('trusted added', lambda r: r['stability']['trusted'].append('MD9XXX'), ['stability.trusted'], []),
            ('stability lower', lambda r: r['stability'].update(mode='observe'), ['stability.mode'], []),
            ('frames on', lambda r: r['debug'].update(frames=True), ['debug.frames'], []),
            ('anonymize off', lambda r: r['debug'].update(anonymize=False), ['debug.anonymize'], []),
            ('frame call', lambda r: r['debug'].update(frame_calls=['MD2XXX']), ['debug.frame_calls'], []),
            ('debug size', lambda r: r['debug'].update(log_mb=50), [], []),
            ('beacon', lambda r: r['beacon'].update(status_interval=600), [], []),
            ('flap damp', lambda r: r['flap_damp'].update(on=True), [], []),
            ('unknown key', lambda r: r.update(future_switch=True), ['future_switch'], ['future_switch']),
            # PRP>CORE-11: route_quality and the protecting limits in their weaker direction
            ('route quality new', lambda r: r['route_quality'].update(MD2XXX=50), ['route_quality.MD2XXX'], []),
            ('min quality down', lambda r: r['params'].update(min_quality=20), ['params.min_quality'], []),
            ('hop limit up', lambda r: r['params'].update(l3_max_lt=40), ['params.l3_max_lt'], []),
            ('max nodes up', lambda r: r['params'].update(max_nodes=900), ['params.max_nodes'], []),
            ('max time on', lambda r: r['params'].update(l3_max_time=60), [], ['params.l3_max_time']),
            ('flood guard up', lambda r: r['stability'].update(new_dest_max=900), ['stability.new_dest_max'], []),
            ('jump factor up', lambda r: r['stability'].update(jump_factor=20), ['stability.jump_factor'], []),
            ('lock shorter', lambda r: r['check'].update(max_block=60), ['check.max_block'], []),
            ('backoff shorter', lambda r: r['check'].update(backoff_max=100), ['check.backoff_max'], []),
            ('probation lower', lambda r: r['check'].update(probation_factor=2), ['check.probation_factor'], []),
            ('share later', lambda r: r['axip_share'].update(anomalies=10), ['axip_share.anomalies'], []),
            ('share window shorter', lambda r: r['axip_share'].update(window=10), ['axip_share.window'], []),
        )
        for name, change, there, back in cases:
            with self.subTest(name):
                got_there, got_back = self.widened(change)
                if there is None:
                    self.assertEqual(len(got_there), 1)
                    self.assertTrue(got_there[0].startswith('bridge.'), got_there)
                else:
                    self.assertEqual(got_there, there)
                self.assertEqual(got_back, back)

    def test_a_key_left_out_is_its_default(self):
        old = base()
        for key, hit in (('auto', 'auto.max_km'), ('check', 'check.blocked'), ('stability', 'stability.mode'),
                         ('axip_share', None), ('enabled', None)):     # allow emptied, enabled off: narrower
            with self.subTest(key):
                new = copy.deepcopy(old)
                del new[key]
                hits = na.routing_widened(old, new)
                if hit is None:
                    self.assertEqual(hits, [])          # default off: narrower
                else:
                    self.assertIn(hit, hits)
        self.assertEqual(na.routing_widened(old, copy.deepcopy(old)), [])
        self.assertEqual(na.routing_widened(rcfg.getNew_routing_cfg(), {}), [])

    def test_text_keys_over_the_wire(self):
        """ a dict key over the wire is text: auto.ports {'1': 1} is the same as {1: 1} """
        old = base()
        new = copy.deepcopy(old)
        new['auto']['ports'] = {'1': 1}
        self.assertEqual(na.routing_widened(old, new), [])

    def test_not_normalizable_counts_as_wider(self):
        old, new = base(), base()
        with mock.patch.object(rcfg, 'normalize_routing_cfg', side_effect=ValueError('x')):
            self.assertEqual(na.routing_widened(old, new), ['routing'])

    def test_step_up_from_the_net(self):
        from core.ui_port.commands import COMMANDS
        old = base()
        new = copy.deepcopy(old)
        new['auto']['unknown'] = True
        who = SimpleNamespace(account='MD5ADM', id=7)
        with mock.patch.object(na, '_stored', lambda area: old):
            self.assertEqual(na.step_up_need(COMMANDS['cfg.set'], {'area': 'routing', 'value': new}, who), 'switch')
            self.assertEqual(na.step_up_need(COMMANDS['cfg.set'], {'area': 'routing', 'value': copy.deepcopy(old)},
                                             who), '')


if __name__ == '__main__':
    unittest.main()
