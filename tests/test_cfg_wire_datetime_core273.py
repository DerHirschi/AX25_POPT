"""
KOORDINATION>CORE-273 (live 31.12.: "UI queries: 'net2:?cfg.get' failed: TypeError('not plain data:
datetime.datetime')", the remote settings got no values for that area): the wire form of the config
(cfg_mirror.to_wire / from_wire) carries datetime, date and timedelta as tags and gives them back as the same type -
never a one-way str() (GCV-8: OK would write another type back). cfg.get, cfg.set and cfg.patch work on such an
area; GCV-13 expect compares the core's datetime with the client's tag. Inventory: every area of the default config
is plain data in wire form, also with time values in lists of dicts. Addresses RFC 5737, calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import cli first)
import datetime
import unittest

from cfg_tmpdir import TmpDataDirMixin

from cfg import cfg_mirror as M
from core.ui_port import wire
from core.ui_port.plain import plain

DT = datetime.datetime(2026, 12, 31, 0, 53, 59, 123456)
AWARE = datetime.datetime(2026, 12, 31, 0, 53, 59, tzinfo=datetime.timezone.utc)
DAY = datetime.date(2026, 12, 31)
SPAN = datetime.timedelta(days=2, seconds=7, microseconds=5)


def over_net(value):
    """ what a network client gets of a config value, and what comes back to the core """
    return M.from_wire(wire.loads(wire.dumps(plain(M.to_wire(value)))))


class TimeTags(unittest.TestCase):
    def test_round_trip_same_types(self):
        value = {'hist': [{'call': 'MD2ABC', 'time': DT, 'utc': AWARE}, {'day': DAY, 'span': SPAN}],
                 'last_run': DT, 'pauses': ({'from': DT, 'for': SPAN},)}
        with self.assertRaises(TypeError):
            plain(value)                            # counter-check: the live failure
        back = over_net(value)
        self.assertEqual(back, value)
        self.assertIs(type(back['hist'][0]['time']), datetime.datetime)
        self.assertEqual(back['hist'][0]['utc'].tzinfo, datetime.timezone.utc)
        self.assertIs(type(back['hist'][1]['day']), datetime.date)
        self.assertIs(type(back['hist'][1]['span']), datetime.timedelta)
        self.assertIs(type(back['pauses']), tuple)

    def test_a_config_dict_that_looks_like_a_tag(self):
        for tag in (M.WIRE_DATETIME, M.WIRE_DATE, M.WIRE_TIMEDELTA):
            with self.subTest(tag=tag):
                odd = {'x': {tag: 'not a time'}}
                self.assertEqual(over_net(odd), odd)

    def test_malformed_tags(self):
        for bad in ({M.WIRE_DATETIME: 'yesterday'}, {M.WIRE_DATE: '2026-13-01'},
                    {M.WIRE_TIMEDELTA: [10 ** 12, 0, 0]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                M.from_wire(bad)
        self.assertEqual(M.from_wire({M.WIRE_TIMEDELTA: [1, 'x', 0]}), {M.WIRE_TIMEDELTA: [1, 'x', 0]})


class Areas(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import Main_CFG
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True

    def test_every_default_area_is_plain(self):
        """ inventory: cfg.get's value of every area of a fresh config is plain data and survives the wire """
        failed = []
        for area in self.cfg.cfg_areas():
            try:
                _version, value = self.cfg.get_area(area)
            except ValueError:
                continue                            # GUI / meta area: not served by cfg.get
            try:
                self.assertEqual(wire.loads(wire.dumps(plain(value))), value)
            except (TypeError, ValueError, AssertionError) as ex:
                failed.append(f'{area}: {ex}')
        self.assertEqual(failed, [])

    def test_every_area_with_time_values_inflated(self):
        """ the live form, blown up: each dict area gets a list of dicts with time values beside its keys (x20) """
        hist = [{'call': f'MD{i % 9 + 1}ABC', 'time': DT + datetime.timedelta(minutes=i), 'day': DAY,
                 'span': SPAN} for i in range(20)]
        failed = []
        for area in self.cfg.cfg_areas():
            try:
                _version, value = self.cfg.get_area(area)
            except ValueError:
                continue
            raw = M.from_wire(value)
            live = dict(raw, zz_hist=hist) if isinstance(raw, dict) else [raw, hist]
            try:
                self.assertEqual(over_net(live), live)
            except (TypeError, ValueError, AssertionError) as ex:
                failed.append(f'{area}: {ex}')
        self.assertEqual(failed, [])

    def test_set_area_takes_the_tags_back(self):
        """ an area holding a datetime in a list of dicts: get -> client -> set writes the same types back """
        area = 'mh_cfg'
        version, value = self.cfg.get_area(area)
        stored = M.from_wire(value)
        stored['dx_alarm_perma_hist'] = {'MD2ABC': {'last': DT, 'seen': [{'time': DT, 'span': SPAN}]}}
        version = self.cfg.set_area(area, stored, version)
        version, value = self.cfg.get_area(area)
        plain(value)
        self.cfg.set_area(area, wire.loads(wire.dumps(value)), version)
        got = self.cfg.get_CFG_MH()['dx_alarm_perma_hist']['MD2ABC']
        self.assertIs(type(got['last']), datetime.datetime)
        self.assertEqual(got['seen'], [{'time': DT, 'span': SPAN}])


class Expect(unittest.TestCase):
    def test_core_datetime_matches_the_clients_tag(self):
        from core.ui_port.cfg_port import Conflict, check_expect
        current = {'0': {'last': DT, 'addr': ('192.0.2.1', 10093)}}
        sent = plain(M.to_wire(current))
        check_expect(current, {'0.last': sent['0']['last']}, {'0.last': sent['0']['last']})
        check_expect(current, {'0.addr': ['192.0.2.2', 10093]}, {'0.addr': sent['0']['addr']})
        check_expect(current, {'0.addr': ['192.0.2.2', 10093]}, {'0.addr': ['192.0.2.1', 10093]})
        with self.assertRaises(Conflict):
            check_expect(current, {'0.last': 1}, {'0.last': {M.WIRE_DATETIME: (DT - SPAN).isoformat()}})


if __name__ == '__main__':
    unittest.main()
