"""
SECURITY>CORE-172 MUSS 1 (PRP>CORE-17, KOORDINATION>CORE-224/225): routing.config_apply - the save of the routing
settings page - from a network admin goes through the rules of cfg.patch on the routing area (FACADE_ITEMS):
routing_widened against the STORED area (never the client's base), step-up 'switch', the notice, the audit keys.
Not locked (the user's line: a remote admin may do all). A read error refuses (fail-closed). Local: unchanged.
Also the directions of the stability limits (SECURITY>CORE-172, PRP>CORE-18): each one weaker one way only.
Calls MD<n>xxx; nothing is written.
"""
import cli  # noqa: F401  (import order)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from core.routing import config as rcfg
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS
from test_routing_failclosed_core162 import base

NAME = 'routing.config_apply'
REC = SimpleNamespace(account='MD5ADM')


def setUpModule():
    from core.ui_port import areas
    areas.load()


def link(call, **kw):
    return dict(rcfg.getNew_link_cfg(), call=call, port_id=1, typ='N', enabled=True, info='x', **kw)


class Apply(unittest.TestCase):
    def setUp(self):
        self.stored = base()
        p = mock.patch.object(na, '_stored', lambda area: copy.deepcopy(self.stored) if area == 'routing' else {})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(na, 'remote_system_on', return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def verdict(self, draft, base_=None, origin='net'):
        args = {'draft': draft, 'base': base_}
        entry = COMMANDS[NAME]
        return (na.refusal(entry, origin, 'admin', args, REC), na.step_up_need(entry, args, REC),
                na.plan_notice(entry, args, REC))

    def draft(self, change):
        new = copy.deepcopy(self.stored)
        change(new)
        return new

    def test_in_facade_items(self):
        self.assertIn(NAME, na.FACADE_ITEMS)
        self.assertIn(NAME, na.ARG_RULES)
        self.assertTrue(COMMANDS[NAME].local_only)

    def test_opening_asks_step_up_and_notice(self):
        cases = (
            ('new link', lambda r: r['links'].append(link('MD9XXX')), 'links.MD9XXX'),
            ('node call', lambda r: r.update(node_call='MD9NOD'), 'node_call'),
            ('mode lower', lambda r: r['stability'].update(mode='off'), 'stability.mode'),
            ('smaller hysteresis', lambda r: r['stability'].update(hyst_pct=5), 'stability.hyst_pct'),
        )
        for what, change, key in cases:
            with self.subTest(what):
                why, need, plan = self.verdict(self.draft(change))
                self.assertEqual(why, '')                       # not locked: step-up instead
                self.assertEqual(need, 'switch')
                self.assertIsNotNone(plan)
                self.assertEqual(plan[0], 'remote_endpoint')
                self.assertIn(key, plan[1])

    def test_text_only_needs_nothing(self):
        why, need, plan = self.verdict(self.draft(lambda r: r['links'][0].update(info='new text')))
        self.assertEqual((why, need), ('', ''))

    def test_old_is_the_stored_area_not_the_clients_base(self):
        """ a base that claims MD9XXX is there already does not hide the new link """
        base_ = self.draft(lambda r: r['links'].append(link('MD9XXX')))
        draft = copy.deepcopy(base_)
        draft['links'].append(link('MD8XXX'))
        why, need, plan = self.verdict(draft, base_)
        self.assertEqual(need, 'switch')
        self.assertIn('links.MD9XXX', plan[1])
        self.assertIn('links.MD8XXX', plan[1])

    def test_merge_like_the_core(self):
        """ what the draft leaves as its base had it is the stored value (admin.apply_config): no change """
        base_ = self.draft(lambda r: r['stability'].update(mode='off'))
        why, need, plan = self.verdict(copy.deepcopy(base_), base_)
        self.assertEqual((why, need), ('', ''))
        items = na._routing_apply_items({'draft': base_, 'base': base_})
        self.assertEqual(items[0][2]['stability']['mode'], 'active')

    def test_cli_rights_stay_the_stored(self):
        items = na._routing_apply_items({'draft': self.draft(lambda r: r.update(cli_rights=99)), 'base': None})
        self.assertEqual(items[0][2]['cli_rights'], self.stored.get('cli_rights', 0))

    def test_read_error_refuses(self):
        def broken(area):
            raise OSError('no config')
        with mock.patch.object(na, '_stored', broken):
            why, need, _plan = self.verdict(self.draft(lambda r: None))
        self.assertEqual(why, na.CORE_ONLY_TEXT)
        self.assertEqual(need, 'always')

    def test_bad_args_refuse(self):
        for args in ({'draft': 'x', 'base': None}, {'draft': {}, 'base': 'x'}):
            with self.subTest(args):
                self.assertEqual(na.refusal(COMMANDS[NAME], 'net', 'admin', args, REC), na.CORE_ONLY_TEXT)

    def test_local_unchanged(self):
        why, _need, _plan = self.verdict(self.draft(lambda r: r.update(node_call='MD9NOD')), origin='local')
        self.assertEqual(why, '')


class Setters(unittest.TestCase):
    """ SECURITY>CORE-172 MUSS 2: the routing setters run dry (their own checks, RoutingAdmin on a copy) and get
    the rules of the routing area; nothing is stored, the real config is not touched """
    def setUp(self):
        self.stored = base()
        self.stored['links'][0]['enabled'] = False
        p = mock.patch.object(na, '_stored', lambda area: copy.deepcopy(self.stored) if area == 'routing' else {})
        p.start()
        self.addCleanup(p.stop)

    def need(self, name, **args):
        entry = COMMANDS[name]
        checked = entry.check_args(args, 'net')
        with mock.patch('cfg.popt_config.POPT_CFG.set_routing_cfg') as real_set, \
                mock.patch('cfg.popt_config.POPT_CFG.save_MAIN_CFG_to_file') as real_save:
            why = na.refusal(entry, 'net', 'admin', checked, REC)
            need = na.step_up_need(entry, checked, REC)
            plan = na.plan_notice(entry, checked, REC)
        self.assertEqual((real_set.call_count, real_save.call_count), (0, 0), name)
        self.assertEqual(why, '', name)
        return need, (plan[1] if plan else '')

    def test_all_routing_setters_are_facade_items(self):
        self.assertEqual([n for n in na.ROUTING_SETTERS if n not in na.FACADE_ITEMS], [])

    def test_opening_and_not(self):
        low = rcfg.CHECK_LIMITS['max_block'][1]
        high = rcfg.CHECK_LIMITS['max_block'][2]
        new = dict(call='MD9XXX', port_id=1, typ='N', alias='NEW', enabled=True)
        old = dict(call='MD2XXX', port_id=1, typ='N', alias='', enabled=False, info='other text')
        cases = (
            ('routing.link_set', dict(call='MD2XXX', port_id=1, values={'enabled': True}), 'links.MD2XXX'),
            ('routing.link_set', dict(call='MD2XXX', port_id=1, values={'enabled': False}), ''),
            ('routing.link_put', dict(link=new, orig=None), 'links.MD9XXX'),
            ('routing.link_put', dict(link=old, orig=['MD2XXX', 1]), ''),
            ('routing.link_delete', dict(call='MD2XXX', port_id=1), ''),
            ('routing.check_set', dict(values={'max_block': low}), 'check.max_block'),
            ('routing.check_set', dict(values={'max_block': high}), ''),
            ('routing.check_block', dict(dest='MD4XXX', nbr='MD2XXX', blocked=False), 'check.blocked'),
            ('routing.check_block', dict(dest='MD6XXX', nbr='MD2XXX', blocked=True), ''),
            ('routing.debug_set', dict(values={'frames': True}), 'debug.frames'),
            ('routing.debug_set', dict(values={'frames': False}), ''),
            ('routing.flap_damp_set', dict(values={'on': False}), ''),
            ('routing.peer_l4para', dict(call='MD3XXX', port_id=1, quality=10), 'route_quality.MD3XXX'),
            ('routing.peer_l4para', dict(call='MD3XXX', port_id=1, quality=200), ''),
        )
        for name, args, key in cases:
            with self.subTest(name, key=key or 'none'):
                need, text = self.need(name, **args)
                self.assertEqual(need, 'switch' if key else '', text)
                if key:
                    self.assertIn(key, text)

    def test_refused_args_are_the_commands_own_answer(self):
        """ an argument the command refuses: no rule hit here, the command refuses with its own reason """
        self.assertEqual(self.need('routing.check_block', dest='MD4XXX', nbr='MD4XXX', blocked=False), ('', ''))


class StabilityDirections(unittest.TestCase):
    """ each limit weaker one way only; the step to the other side is free (strengthening needs no step-up) """
    def widened(self, key, value):
        old = base()
        new = copy.deepcopy(old)
        new['stability'][key] = value
        return na.routing_widened(old, new), na.routing_widened(new, old)

    def test_lower_is_weaker(self):
        for key in ('hyst_pct', 'hyst_min', 'echo_hold_s', 'report_min_s', 'demote_factor', 'release_quiet',
                    'min_hop_tt'):
            low = rcfg.STABILITY_LIMITS[key][1]
            with self.subTest(key):
                self.assertEqual(self.widened(key, low), ([f'stability.{key}'], []))

    def test_higher_is_weaker(self):
        for key in ('new_dest_max', 'jump_factor', 'demote_hits'):
            high = rcfg.STABILITY_LIMITS[key][2]
            with self.subTest(key):
                self.assertEqual(self.widened(key, high), ([f'stability.{key}'], []))

    def test_every_limit_has_a_direction(self):
        """ a new key of STABILITY_LIMITS: any change wider until its direction is decided (fail-closed) """
        directed = set(na.PROTECT_UP['stability']) | set(na.PROTECT_DOWN['stability'])
        self.assertEqual(sorted(set(rcfg.STABILITY_LIMITS) - directed), [])
        with mock.patch.dict(na.PROTECT_DOWN, {'stability': ('hyst_min',)}):
            old = base()
            new = copy.deepcopy(old)
            new['stability']['hyst_pct'] = old['stability']['hyst_pct'] + 5
            self.assertEqual(na.routing_widened(old, new), ['stability.hyst_pct'])


if __name__ == '__main__':
    unittest.main()
