"""K1 (doc/protokolle/bbs_forward.md 3.23, MUSS, user 28.12.): kept settings stay valid. An older config (partners
MD1BBS-MD4BBS with rules, AutoPath, bl_dist_out, windows) loads with every key and value, the new keys stay missing
and count as "as before", and the route choice for a fixed table of PN and bulletin cases is the one of the
version before the new keys (R78/R79 head). A new partner gets the factory values written, the old ones not.
Invented calls (MD<n>xxx)."""
import copy
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_pn_route as pr
from bbs import bbs_cfg_compat as k1
from cfg import popt_config
from gui.bbs_gui.bbs_settings import partner_model as pm

WINDOW = {'days': [0, 1, 2, 3, 4], 'start': '06:00', 'end': '22:00'}
OLD = {     # as an older version stored it: no K1 key
    'MD1BBS': dict(dest_call='MD1BBS', port_id=0, regio='#HH.DEU.EU', pn_fwd=True, bl_fwd=True,
                   pn_fwd_h_out=['NRW'], bl_dist_out=['DL', 'EU'], fwd_mode='AUTO', fwd_window=WINDOW),
    'MD2BBS': dict(dest_call='MD2BBS', port_id=0, regio='#M.BAY.DEU.EU', pn_fwd=True, bl_fwd=True,
                   pn_fwd_bbs_out=['MD7BBS'], bl_dist_out=['BAY'], bl_top_out=['ALL'], fwd_mode='AUTO'),
    'MD3BBS': dict(dest_call='MD3BBS', port_id=1, regio='#B.DEU.EU', pn_fwd=False, bl_fwd=True,
                   bl_dist_out=['DL'], fwd_mode='AUTO'),
    'MD4BBS': dict(dest_call='MD4BBS', port_id=1, regio='#OE.AUT.EU', pn_fwd=True, bl_fwd=False,
                   pn_fwd_h_out=['AUT'], pn_fwd_auto_path=True, fwd_mode='AUTO'),
}
# the route choice of the version before the K1 keys (measured on the R79 head with OLD): (to, at) -> (partner, why)
PN_TABLE = {
    ('MD5USR', 'MD1BBS'): ('MD1BBS', 'direct'),
    ('MD5USR', 'MD2BBS.#M.BAY.DEU.EU'): ('MD2BBS', 'direct'),
    ('MD5USR', 'MD7BBS.#X.NRW.DEU.EU'): ('MD2BBS', 'rule'),
    ('MD5USR', 'MD8BBS.#Y.NRW.DEU.EU'): ('MD1BBS', 'rule'),
    ('MD5USR', 'MD9BBS.#W.AUT.EU'): ('MD4BBS', 'rule'),
    ('MD5USR', 'MD3BBS.#B.DEU.EU'): ('', 'no_route'),
    ('MD5USR', 'MD6BBS.#Z.FRA.EU'): ('', 'no_route'),
    ('MD5USR', 'MD5OWN'): ('', 'local'),
    ('MD5USR', ''): ('', 'local'),
}
BL_TABLE = {
    ('ALL', 'DL'): ['MD1BBS', 'MD2BBS', 'MD3BBS'],
    ('ALL', 'BAY'): ['MD2BBS'],
    ('WX', 'EU'): ['MD1BBS'],
    ('ALL', 'WW'): ['MD2BBS'],
    ('TEST', 'BAY'): ['MD2BBS'],
}


def load(partners: dict) -> dict:
    """ the loader of a kept config (Main_CFG._update_BBS_partner_CFGs) on a copy """
    cfg = object.__new__(popt_config.Main_CFG)
    cfg._config = {'bbs_main': {'fwd_bbs_cfg': copy.deepcopy(partners)}}
    cfg._update_BBS_partner_CFGs()
    return cfg._config['bbs_main']['fwd_bbs_cfg']


@mock.patch('bbs.bbs_main.POPT_CFG.get_stat_CFGs_by_typ', return_value=['MD5ABC'])
class Routes(unittest.TestCase):
    def box(self, partners):
        b = pr.box(fwd_cfg=partners, pms=dict(user='MD5OWN'))
        b._own_bbs_address = 'MD5OWN.#TST.DEU.EU'
        return b

    def check(self, b):
        for (to, at), want in PN_TABLE.items():
            with self.subTest(pn=f'{to}@{at}'):
                res = b.pn_route(to, at)
                self.assertEqual((res['partner'] or '', res['reason']), want)
        for (topic, dist), want in BL_TABLE.items():
            with self.subTest(bl=f'{topic}@{dist}'):
                msg = dict(mid=1, receiver=topic, recipient_bbs=dist, message_type='B', sender='MD5USR',
                           sender_bbs='MD5OWN.#TST.DEU.EU', bid_mid='1_MD5OWN', path=[])
                self.assertEqual(sorted(b._get_fwd_bbs_bl(msg, trace=[])), want)

    def test_old_config_as_before(self, _m):
        self.check(self.box(load(OLD)))

    def test_new_keys_at_their_factory_values_change_nothing_today(self, _m):
        partners = load(OLD)
        for entry in partners.values():
            k1.factory_new_partner(entry)
        self.check(self.box(partners))


class Load(unittest.TestCase):
    def test_every_old_key_and_value_kept_new_keys_missing(self):
        loaded = load(OLD)
        for call, old in OLD.items():
            for key, value in old.items():
                with self.subTest(call=call, key=key):
                    self.assertEqual(loaded[call][key], value)
            self.assertEqual(k1.missing_keys(loaded[call]),
                             sorted(k for k, spec in k1.NEW_KEYS.items() if spec['scope'] == 'partner'))
            self.assertEqual(k1.new_key(loaded[call], 'wp_out'), 'off')
            self.assertEqual(k1.new_key(loaded[call], 'wp_out_interval'), 'daily')

    def test_saved_and_loaded_again(self):
        """ load -> save -> load: nothing old lost, a written K1 value stays """
        once = load(OLD)
        once['MD2BBS']['wp_out'] = 'auto'
        twice = load(once)
        self.assertEqual(twice['MD2BBS']['wp_out'], 'auto')
        self.assertNotIn('wp_out', twice['MD1BBS'])
        for call, old in OLD.items():
            for key, value in old.items():
                self.assertEqual(twice[call][key], value)

    def test_new_keys_never_factory_filled(self):
        """ the loader fills every key of getNew_BBS_FWD_cfg into a kept record: no K1 key may be there """
        from cfg.default_config import getNew_BBS_FWD_cfg, getNew_BBS_cfg
        self.assertEqual(set(k1.NEW_KEYS) & (set(getNew_BBS_FWD_cfg()) | set(getNew_BBS_cfg())), set())


class Helpers(unittest.TestCase):
    def test_new_key(self):
        self.assertEqual(k1.new_key({}, 'wp_out'), 'off')
        self.assertEqual(k1.new_key({'wp_out': 'auto'}, 'wp_out'), 'auto')
        self.assertEqual(k1.new_key({'wp_out': 'yes'}, 'wp_out'), 'off')          # not allowed: old
        self.assertEqual(k1.new_key({'wp_out': None}, 'wp_out'), 'off')
        self.assertEqual(k1.new_key(None, 'wp_out_interval'), 'daily')
        self.assertEqual(k1.new_key({}, 'wp_out', old='on'), 'on')

    def test_registry(self):
        for key, spec in k1.NEW_KEYS.items():
            with self.subTest(key=key):
                self.assertIn(spec['scope'], ('partner', 'box'))
                if spec['values'] == k1.HOURS:                 # T4 wp_ask_gap_h: hours 1..168
                    self.assertTrue(1 <= spec['old'] <= 168 and 1 <= spec['factory'] <= 168)
                elif spec['values'] not in (k1.WINDOW, k1.THEMES):
                    self.assertIn(spec['old'], spec['values'])
                    self.assertIn(spec['factory'], spec['values'])
                self.assertTrue(spec['stage'])

    def test_reach_keys_missing_means_off_and_none(self):
        """ PRIO 158 (SECURITY>BBS-98 SOLL 1): reach_probe / reach_window missing = off / nothing taken over """
        self.assertIs(k1.new_key({}, 'reach_probe'), False)
        self.assertIs(k1.new_key({'reach_probe': 1}, 'reach_probe'), False)
        self.assertIs(k1.new_key({'reach_probe': True}, 'reach_probe'), True)
        self.assertIsNone(k1.new_key({}, 'reach_window'))
        self.assertIsNone(k1.new_key({'reach_window': {'window_from': '25:00', 'window_to': '01:00'}}, 'reach_window'))
        self.assertEqual(k1.new_key({'reach_window': {'window_from': '22:00', 'window_to': '06:00'}}, 'reach_window'),
                         {'window_from': '22:00', 'window_to': '06:00', 'window_days': []})

    def test_reach_keys_not_written_for_a_new_partner(self):
        self.assertFalse({'reach_probe', 'reach_window'} & set(k1.factory_new_partner({})))

    def test_factory_install_writes_box_keys_only(self):
        cfg = k1.factory_new_install({})
        self.assertEqual(set(cfg), {k for k, s in k1.NEW_KEYS.items() if s['scope'] == 'box'})


class NewPartner(unittest.TestCase):
    def test_gui_new_partner_gets_the_factory_values_old_ones_not(self):
        pms = {'user': 'MD5OWN', 'fwd_bbs_cfg': load(OLD)}
        new, err = pm.new_partner(pms, 'MD6BBS')
        self.assertEqual(err, '')
        self.assertEqual(new['fwd_bbs_cfg']['MD6BBS']['wp_out'], 'off')
        self.assertEqual(new['fwd_bbs_cfg']['MD6BBS']['wp_out_interval'], 'daily')
        for call in OLD:
            self.assertNotIn('wp_out', new['fwd_bbs_cfg'][call])

    def test_console_new_partner(self):
        import test_bbs_console_partner as tcp
        from bbs import bbs_console_partner as bcp
        run = tcp.Base('run_spec')
        run.setUp()
        self.addCleanup(mock.patch.stopall)
        cfg = tcp.FakeCfg()
        cfg.bbs['fwd_bbs_cfg'] = load(OLD)
        self.assertEqual(run.run_spec(cfg, 'md6bbs,1'), bcp.EXIT_OK)
        self.assertEqual(cfg.bbs['fwd_bbs_cfg']['MD6BBS']['wp_out'], 'off')
        self.assertEqual(run.run_spec(cfg, 'md1bbs,1'), bcp.EXIT_OK)          # a change: no K1 key written
        self.assertNotIn('wp_out', cfg.bbs['fwd_bbs_cfg']['MD1BBS'])


if __name__ == '__main__':
    unittest.main()
