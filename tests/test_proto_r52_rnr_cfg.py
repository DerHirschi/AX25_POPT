"""
DEV-Testwache R52, against doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 5.7 (settings, factory values, ranges, 'parm_'
prefix, broken / missing values, old configurations), 5.6 (rnr_courtesy_ui factory no, RNR-K1), 5.1 (interlinks
only with their own setting, max_s 0 = off), 5.2 / 5.3 (help texts) and 7 (a link's own setting wins).
"""
import logging
import unittest

from ax25.ax25_l3.rnr_courtesy import courtesy_cfg
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from tests.test_proto_r52_rnr_reasons import make_link, peer_i

SPEC_INT = {                                    # 5.7: default, low, high
    'rnr_courtesy_hold_s': (10, 2, 120),
    'rnr_courtesy_max_s': (120, 0, 600),
    'rnr_courtesy_rr_min_s': (10, 5, 120),
    'rnr_courtesy_active_s': (30, 5, 300),
}
SPEC_BOOL = {'rnr_courtesy': False, 'rnr_courtesy_ui': False, 'rnr_courtesy_own': False}


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class TestFactory(unittest.TestCase):

    def test_port_factory_values(self):
        factory = getNew_port_cfg()
        for name, (default, _low, _high) in SPEC_INT.items():
            self.assertEqual(factory['parm_' + name], default, name)
        for name, default in SPEC_BOOL.items():
            self.assertIs(factory['parm_' + name], default, name)

    def test_ui_factory_no(self):
        """ 5.6 decision 2 (RNR-K1): beacons and APRS do not start the courtesy by default """
        self.assertIs(getNew_port_cfg()['parm_rnr_courtesy_ui'], False)
        self.assertIs(courtesy_cfg(getNew_port_cfg())['rnr_courtesy_ui'], False)
        self.assertIs(courtesy_cfg({})['rnr_courtesy_ui'], False)

    def test_empty_and_none(self):
        expected = dict({k: v[0] for k, v in SPEC_INT.items()}, **SPEC_BOOL)
        self.assertEqual(courtesy_cfg({}), expected)
        self.assertEqual(courtesy_cfg(None), expected)
        self.assertEqual(courtesy_cfg(None, None), expected)


class TestRanges(unittest.TestCase):
    """ 5.7: out of range is clipped, a broken or missing value gives the default """

    def test_limits_table(self):
        for name, (_default, low, high) in SPEC_INT.items():
            self.assertEqual(PORT_LIMITS['parm_' + name], (low, high), name)

    def test_clipping_at_both_ends(self):
        for name, (_default, low, high) in SPEC_INT.items():
            with self.subTest(name):
                self.assertEqual(courtesy_cfg({'parm_' + name: low - 1})[name], low)
                self.assertEqual(courtesy_cfg({'parm_' + name: low})[name], low)
                self.assertEqual(courtesy_cfg({'parm_' + name: high})[name], high)
                self.assertEqual(courtesy_cfg({'parm_' + name: high + 1})[name], high)
                self.assertEqual(courtesy_cfg({'parm_' + name: 10 ** 9})[name], high)

    def test_broken_values(self):
        for name, (default, _low, _high) in SPEC_INT.items():
            for raw in (None, 'kaputt', '', [], {}, object()):
                with self.subTest(name=name, raw=raw):
                    self.assertEqual(courtesy_cfg({'parm_' + name: raw})[name], default)

    def test_text_numbers(self):
        self.assertEqual(courtesy_cfg({'parm_rnr_courtesy_hold_s': '15'})['rnr_courtesy_hold_s'], 15)
        self.assertEqual(courtesy_cfg({'parm_rnr_courtesy_hold_s': '15.9'})['rnr_courtesy_hold_s'], 15)

    def test_booleans(self):
        for raw, value in ((True, True), (1, True), ('ja', True), ('yes', True), ('on', True), ('1', True),
                           (False, False), (0, False), ('nein', False), ('no', False), ('off', False)):
            with self.subTest(raw=raw):
                self.assertIs(courtesy_cfg({'parm_rnr_courtesy_ui': raw})['rnr_courtesy_ui'], value)
        for raw in (None, 'vielleicht', [], 'x'):
            with self.subTest(raw=raw):
                self.assertIs(courtesy_cfg({'parm_rnr_courtesy_own': raw})['rnr_courtesy_own'], False)

    def test_link_names_without_prefix(self):
        """ 5.7: port keys 'parm_' + name, the link API by name; a link override with the prefix is no setting """
        cfg = courtesy_cfg({'parm_rnr_courtesy_hold_s': 20}, {'rnr_courtesy_hold_s': 3})
        self.assertEqual(cfg['rnr_courtesy_hold_s'], 3)
        self.assertEqual(courtesy_cfg({'rnr_courtesy_hold_s': 20})['rnr_courtesy_hold_s'], 10)


class TestOldConfig(unittest.TestCase):
    """ 5.7: old configurations get the defaults (courtesy off) """

    def test_old_port_cfg_loaded(self):
        from cfg.popt_config import _typed_record
        old = {k: v for k, v in getNew_port_cfg().items() if 'rnr_courtesy' not in k}
        loaded = _typed_record(getNew_port_cfg(), old, 'Port CFG test')
        cfg = courtesy_cfg(loaded)
        self.assertEqual(cfg, dict({k: v[0] for k, v in SPEC_INT.items()}, **SPEC_BOOL))

    def test_saved_value_stays(self):
        """ changelog: a saved rnr_courtesy_ui (yes, before RNR-K1) stays """
        from cfg.popt_config import _typed_record
        loaded = _typed_record(getNew_port_cfg(), {'parm_rnr_courtesy_ui': True, 'parm_rnr_courtesy_max_s': 60},
                               'Port CFG test')
        self.assertIs(loaded['parm_rnr_courtesy_ui'], True)
        self.assertEqual(courtesy_cfg(loaded)['rnr_courtesy_max_s'], 60)

    def test_link_with_an_old_port_cfg_is_not_courteous(self):
        link = make_link(self, on=None)
        for key in [k for k in link.c._port_cfg if 'rnr_courtesy' in k]:
            del link.c._port_cfg[key]
        link.run(1.0, [peer_i(0, 0.5)])
        self.assertFalse(link.c.courtesy_active())
        self.assertFalse(link.c.courtesy_heard())


class TestLinkAndPort(unittest.TestCase):
    """ 7: the port setting is a default only, a link's own setting wins; 5.1: max_s 0 = off, interlinks """

    def test_port_on_link_off(self):
        link = make_link(self, on=False, parm_rnr_courtesy=True)
        self.assertFalse(link.c.courtesy_active())

    def test_port_off_link_on(self):
        link = make_link(self, on=True, parm_rnr_courtesy=False)
        self.assertTrue(link.c.courtesy_active())

    def test_link_back_to_the_port(self):
        link = make_link(self, on=False, parm_rnr_courtesy=True)
        link.c.set_courtesy(None)
        self.assertTrue(link.c.courtesy_active())

    def test_link_override_values(self):
        link = make_link(self, on=None, parm_rnr_courtesy=True, parm_rnr_courtesy_hold_s=20)
        link.c.set_courtesy(None, rnr_courtesy_hold_s=3)
        self.assertEqual(link.c.courtesy_cfg()['rnr_courtesy_hold_s'], 3)
        link.run(1.0, [peer_i(0, 0.5)])
        link.c.courtesy_heard()
        link.run(3.8)
        self.assertIn('courtesy', link.c.busy_reasons())
        link.run(4.3)
        self.assertEqual(link.c.busy_reasons(), (), 'hold 3 s of the link, not 20 s of the port')

    def test_max_zero_is_off(self):
        link = make_link(self, on=True, parm_rnr_courtesy_max_s=0)
        self.assertFalse(link.c.courtesy_active())
        link.c.set_courtesy(True, rnr_courtesy_max_s=0)
        self.assertFalse(link.c.courtesy_active())

    def test_interlink_default_off(self):
        link = make_link(self, on=None, parm_rnr_courtesy=True)
        link.c.l3_link = object()
        self.assertFalse(link.c.courtesy_active(), 'NET/ROM interlink: not by the port setting')
        link.c.set_courtesy(True)
        self.assertTrue(link.c.courtesy_active(), 'on with the setting of the link')

    def test_switched_off_while_holding(self):
        link = make_link(self, on=True)
        link.run(1.0, [peer_i(0, 0.5)])
        link.c.courtesy_heard()
        link.run(1.3)
        n = len(link.out)
        link.c.set_courtesy(False)
        link.run(1.6)
        self.assertEqual([o[1] for o in link.out[n:]], ['RR'])
        self.assertFalse(link.c.courtesy_stats()['holding'])


class TestSchemaAndHelp(unittest.TestCase):

    def _entries(self):
        from cfg.schema import ax25 as schema
        return {entry.get('path'): entry for entry in schema.ENTRIES}

    def test_every_setting_in_the_schema(self):
        entries = self._entries()
        for name in list(SPEC_INT) + list(SPEC_BOOL):
            path = 'port_cfgs.*.parm_' + name
            self.assertIn(path, entries, name)
        for name, (_d, low, high) in SPEC_INT.items():
            self.assertEqual(tuple(entries['port_cfgs.*.parm_' + name]['range']), (low, high), name)

    def test_help_not_tested_with_foreign_peers(self):
        """ 5.2: until a foreign peer is tested the setting help says so and to lower the upper limit """
        help_ = ' '.join(self._entries()['port_cfgs.*.parm_rnr_courtesy']['help'])
        for word in ('TNN', 'TheNet', 'BPQ', 'upper limit'):
            self.assertIn(word, help_)

    def test_help_ui_names_aprs(self):
        help_ = ' '.join(self._entries()['port_cfgs.*.parm_rnr_courtesy_ui']['help'])
        self.assertIn('APRS', help_)


if __name__ == '__main__':
    unittest.main()
