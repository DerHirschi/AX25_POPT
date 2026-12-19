"""Autorouting GUI without Tk: texts / rows (gui/routing/auto_model.py), the draft block
routing['auto'], validation warnings and 'save and apply' together with other tabs."""
import copy
import unittest
from unittest.mock import MagicMock

from core.routing.admin import RoutingAdmin
from core.routing.config import normalize_routing_cfg
from core.routing.config_check import validate, WARNING, ERROR
from gui.routing import auto_model as am
from tests.test_routing_config_check import draft, keys, FakeCfg


def get(key):
    """String table stand-in: the key itself, formats keep their placeholders."""
    texts = {'rt_auto_col': 'Auto, {km}, {source}', 'rt_auto_km_unknown': '? km',
             'rt_auto_info': '{ports}|{active}|{max}|{added}|{refused}'}
    return texts.get(key, key)


class TestAutoModel(unittest.TestCase):
    def test_mode_texts_follow_the_modes(self):
        self.assertEqual(am.mode_texts(get), [f'rt_auto_mode_{m}' for m in range(5)])

    def test_peer_column(self):
        self.assertEqual(am.peer_auto_text(get, dict(auto=False)), '')
        self.assertEqual(am.peer_auto_text(get, dict(auto=True, auto_km=12.4, auto_source='nodes')),
                         'Auto, 12 km, rt_auto_src_nodes')
        self.assertEqual(am.peer_auto_text(get, dict(auto=True, auto_km=None, auto_source='link')),
                         'Auto, ? km, rt_auto_src_link')

    def test_peer_column_shows_locks(self):
        peer = dict(auto=True, auto_km=5, auto_source='link')
        self.assertEqual(am.lock_text(get, peer), '')
        self.assertEqual(am.peer_auto_text(get, dict(peer, lock_export_all=True)),
                         'Auto, 5 km, rt_auto_src_link, rt_auto_locked_export')
        self.assertEqual(am.peer_auto_text(get, dict(peer, lock_transit_all=True)),
                         'Auto, 5 km, rt_auto_src_link, rt_auto_locked_transit')
        self.assertEqual(am.peer_auto_text(get, dict(peer, lock_export_all=True, lock_transit_all=True)),
                         'Auto, 5 km, rt_auto_src_link, rt_auto_locked_both')
        # a configured link shows nothing, even with lock flags
        self.assertEqual(am.peer_auto_text(get, dict(auto=False, lock_export_all=True)), '')

    def test_reasons_mode_and_own_are_translated(self):
        self.assertEqual(am.reason_text(get, 'mode'), 'rt_auto_reason_mode')
        self.assertEqual(am.reason_text(get, 'own'), 'rt_auto_reason_own')

    def test_every_reason_and_lock_text_is_in_the_string_table(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as tab
        keys_needed = [f'rt_auto_reason_{r}' for r in am.REASONS] + [
            'rt_auto_locked_export', 'rt_auto_locked_transit', 'rt_auto_locked_both', 'rt_auto_locked_none',
            'rt_auto_lock_export', 'rt_auto_lock_transit', 'rt_auto_lock_hint', 'rt_link_detail_auto_lock']
        for key in keys_needed:
            self.assertEqual(len(tab[key]), 11, key)

    def test_refused_rows_newest_first_and_reason_translated(self):
        auto = dict(refused=[
            dict(call='FAR1', port_id=1, reason='too_far', km=512.0, source='nodes', count=3, first=10, last=20),
            dict(call='X1', port_id=2, reason='unknown_distance', km=None, source='link', count=1, first=30,
                 last=30),
            dict(call='Y1', port_id=2, reason='odd', km=None, source='', count=1, first=1, last=1)])
        rows = am.refused_rows(get, auto, lambda ts: f'age{ts}')
        self.assertEqual([r[0] for r in rows], ['X1|2', 'FAR1|1', 'Y1|2'])
        self.assertEqual(rows[1][1], ('FAR1', 1, 'rt_auto_reason_too_far', '512 km', 'rt_auto_src_nodes', 3,
                                      'age10', 'age20'))
        self.assertEqual(rows[2][1][2], 'odd')          # unknown reason: shown as it is

    def test_info_line(self):
        self.assertEqual(am.auto_info(get, dict(cfg=dict(ports={}))), 'rt_auto_info_off')
        auto = dict(cfg=dict(ports={2: 2, 0: 4}, max_links=10), links=[{}], added=3, refused=[{}, {}])
        self.assertEqual(am.auto_info(get, auto), '0:rt_auto_mode_4 2:rt_auto_mode_2|1|10|3|2')

    def test_collect_auto(self):
        base = dict(ports={1: 2, 5: 1}, max_km=0, unknown=False, max_links=10, idle_min=30)
        auto = am.collect_auto(base, {1: 0, 2: 4}, dict(max_km='150', unknown=True, idle_min='5'))
        self.assertEqual(auto['ports'], {2: 4, 5: 1})   # 1 switched off, 5 has no widget: kept
        self.assertEqual((auto['max_km'], auto['unknown'], auto['idle_min'], auto['max_links']),
                         ('150', True, '5', 10))
        self.assertEqual(base['ports'], {1: 2, 5: 1})   # base untouched

    def test_collect_auto_locks(self):
        base = dict(ports={}, lock_export=False, lock_transit=True)
        auto = am.collect_auto(base, {}, dict(lock_export=1, lock_transit=0))
        self.assertEqual((auto['lock_export'], auto['lock_transit']), (True, False))
        auto = am.collect_auto(base, {}, {})        # no widget values: kept
        self.assertEqual((auto['lock_export'], auto['lock_transit']), (False, True))

    def test_link_prefill(self):
        link = am.link_from_auto(dict(call='NEAR1', port_id=2, soll_typ='I', typ='I', digis=['D1', 'D2', 'D3']))
        self.assertEqual((link['call'], link['port_id'], link['typ'], link['digis']), ('NEAR1', 2, 'I', ['D1', 'D2']))
        self.assertEqual(am.MODE_TYPE, {1: 'N-', 2: 'I', 3: 'F', 4: 'N'})


class TestAutoValidate(unittest.TestCase):
    def test_port_without_node_call_warns(self):
        problems = validate(draft(auto=dict(ports={2: 2, 3: 4})), node_ports=[2], own_locator='JO31NK')
        self.assertEqual([p.args for p in problems if p.key == 'rt_val_auto_port_not_node'], [dict(port=3)])
        self.assertTrue(all(p.level == WARNING for p in problems if p.key.startswith('rt_val_auto')))

    def test_km_without_locator_warns(self):
        self.assertIn('rt_val_auto_km_no_locator',
                      keys(validate(draft(auto=dict(ports={2: 2}, max_km=100)), node_ports=[2], own_locator=''),
                           WARNING))
        for auto, loc in ((dict(ports={2: 2}, max_km=100), 'JO31NK'), (dict(ports={2: 2}, max_km=0), ''),
                          (dict(ports={}, max_km=100), '')):
            self.assertNotIn('rt_val_auto_km_no_locator', keys(validate(draft(auto=auto), own_locator=loc)))

    def test_not_checked_without_context(self):
        problems = validate(draft(auto=dict(ports={9: 4}, max_km=100)))
        self.assertFalse(any(p.key.startswith('rt_val_auto') for p in problems))

    def test_range_is_an_error(self):
        problems = validate(draft(auto=dict(ports={}, max_links='0', idle_min='abc')))
        self.assertEqual({p.where for p in problems if p.level == ERROR}, {'auto max_links', 'auto idle_min'})


class TestAutoSave(unittest.TestCase):
    def setUp(self):
        self.eng = MagicMock()
        self.eng.popt = None
        self.cfg = FakeCfg(draft())
        self.admin = RoutingAdmin(self.eng)
        self.admin._cfg = lambda: self.cfg

    def test_editor_change_is_stored(self):
        base = self.cfg.get_routing_cfg()
        new = copy.deepcopy(base)
        new['auto'] = am.collect_auto(new['auto'], {2: 2}, dict(max_km='80', unknown=True))
        result = self.admin.apply_config(new, base=base)
        self.assertEqual(self.cfg.routing['auto']['ports'], {2: 2})
        self.assertEqual((self.cfg.routing['auto']['max_km'], self.cfg.routing['auto']['unknown']), (80, True))
        self.assertEqual(result['overwritten'], [])

    def test_console_change_survives_an_untouched_editor(self):
        base = self.cfg.get_routing_cfg()
        self.admin.auto_set(ports={2: 4}, max_links=5)          # CLI ROUTING AUTO meanwhile
        new = copy.deepcopy(base)
        new['alias'] = 'NEWAL'
        new['auto'] = am.collect_auto(new['auto'], {2: 0}, dict(max_links=str(base['auto']['max_links'])))
        result = self.admin.apply_config(new, base=base)
        self.assertEqual(self.cfg.routing['auto']['ports'], {2: 4})
        self.assertEqual(self.cfg.routing['auto']['max_links'], 5)
        self.assertEqual(result['overwritten'], [])

    def test_conflict_editor_wins_and_is_reported(self):
        base = self.cfg.get_routing_cfg()
        self.admin.auto_set(max_km=50)
        new = copy.deepcopy(base)
        new['auto'] = am.collect_auto(new['auto'], {}, dict(max_km='200'))
        result = self.admin.apply_config(new, base=base)
        self.assertEqual(self.cfg.routing['auto']['max_km'], 200)
        self.assertEqual(result['overwritten'], ['auto.max_km'])

    def test_lock_switches_are_stored(self):
        base = self.cfg.get_routing_cfg()
        new = copy.deepcopy(base)
        new['auto'] = am.collect_auto(new['auto'], {}, dict(lock_export=True, lock_transit=True))
        result = self.admin.apply_config(new, base=base)
        self.assertEqual((self.cfg.routing['auto']['lock_export'], self.cfg.routing['auto']['lock_transit']),
                         (True, True))
        self.assertEqual(result['overwritten'], [])

    def test_console_lock_survives_an_untouched_editor(self):
        base = self.cfg.get_routing_cfg()
        self.admin.auto_set(lock_transit=True)                   # CLI ROUTING AUTO TRANSITLOCK ON
        new = copy.deepcopy(base)
        new['alias'] = 'NEWAL'
        new['auto'] = am.collect_auto(new['auto'], {}, dict(lock_export=False, lock_transit=False))
        self.admin.apply_config(new, base=base)
        self.assertTrue(self.cfg.routing['auto']['lock_transit'])

    def test_default_stays_off(self):
        auto = normalize_routing_cfg({'version': 2})['auto']
        self.assertEqual(auto['ports'], {})
        self.assertEqual((auto['lock_export'], auto['lock_transit']), (False, False))


if __name__ == '__main__':
    unittest.main()


class TestAutoLinkOff(unittest.TestCase):
    """Automatic links in Konfiguration › Node und Links and 'Link on/off' in Betrieb › Links."""
    PEER = dict(call='DB0NAH', alias='NAH', port_id=2, typ='N', soll_typ='I', digis=['DB0DIG'], auto=True)

    def test_link_off_is_a_disabled_configured_link(self):
        from core.routing.config import getNew_link_cfg, normalize_link
        link = normalize_link(dict(getNew_link_cfg(), **am.link_off_from_auto(self.PEER)))
        self.assertEqual((link['call'], link['port_id'], link['typ'], link['enabled']), ('DB0NAH', 2, 'I', False))
        self.assertEqual(link['digis'], ['DB0DIG'])

    def test_link_off_stored_by_admin_wins_against_autorouting(self):
        from core.routing.config import getNew_link_cfg
        eng = MagicMock()
        eng.popt = None
        cfg = FakeCfg(draft())
        admin = RoutingAdmin(eng)
        admin._cfg = lambda: cfg
        admin.link_put(dict(getNew_link_cfg(), **am.link_off_from_auto(self.PEER)), None)
        stored = [lk for lk in cfg.routing['links'] if lk['call'] == 'DB0NAH']
        self.assertEqual(len(stored), 1)
        self.assertFalse(stored[0]['enabled'])

    def test_config_rows_only_for_auto_links_without_entry(self):
        peers = [self.PEER, dict(self.PEER, call='DB0CFG', auto=False), dict(self.PEER, call='DM0AUT', port_id=1)]
        links = [dict(call='DM0AUT', port_id=1)]
        snap = dict(peers=peers)
        self.assertEqual([p['call'] for p in am.auto_peers_for_config(snap, links)], ['DB0NAH'])
        self.assertEqual(am.auto_peers_for_config(None, links), [])
        self.assertEqual(am.auto_iid(self.PEER), 'auto|DB0NAH|2')

    def test_taken_over_link_with_stale_flag_is_not_auto(self):
        # the core keeps the peer object (auto=True) when a configured link replaces the auto link;
        # the autorouting list of the snapshot no longer has it
        snap = dict(peers=[self.PEER], auto=dict(links=[]))
        self.assertFalse(am.is_auto_link(self.PEER, snap))
        self.assertEqual(am.auto_peers_for_config(snap, []), [])
        snap['auto']['links'] = [dict(call='DB0NAH', port_id=2)]
        self.assertTrue(am.is_auto_link(self.PEER, snap))
        self.assertTrue(am.is_auto_link(self.PEER, dict(peers=[self.PEER])))     # snapshot without part
        self.assertFalse(am.is_auto_link(dict(self.PEER, auto=False), snap))
