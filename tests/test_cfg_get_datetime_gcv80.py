"""
GCV-80 (live 2.127.101, remote GUI as admin): "UI queries: 'netN:?cfg.get' failed: TypeError('not plain data:
datetime.datetime')". core/ui_port/plain walks every dict, list and tuple (isinstance), cfg_mirror.to_wire walked only
the exact types: a datetime in an OrderedDict / defaultdict / list subclass / namedtuple of the config went untagged
to plain(). Now to_wire walks them alike. Checked on the facade's own way (cfg.get, plain, wire.dumps/loads,
from_wire) for every config area with a datetime in each container form; the local value stays as it was.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import collections
import copy
import datetime
import types
import unittest
from unittest import mock

from cfg.cfg_mirror import from_wire, to_wire
from cfg.popt_config import POPT_CFG
from core.ui_port import cfg_port, wire
from core.ui_port.plain import plain

STAMP = datetime.datetime(2026, 12, 31, 4, 5, 6, 789)
Pair = collections.namedtuple('Pair', 'at n')


class StampDT(datetime.datetime):
    """ a datetime subclass (as some libraries hand out) """


class Rows(list):
    pass


def shapes():
    """ name -> (config value with a datetime inside, the datetime path in the value coming back) """
    dd = collections.defaultdict(list)
    dd['seen'].append(STAMP)
    return {
        'ordereddict': (collections.OrderedDict(at=STAMP), lambda v: v['at']),
        'defaultdict': (dd, lambda v: v['seen'][0]),
        'list subclass': (Rows([STAMP]), lambda v: v[0]),
        'namedtuple': (Pair(STAMP, 1), lambda v: v[0]),
        'mappingproxy': (types.MappingProxyType({'at': STAMP}), lambda v: v['at']),
        'datetime subclass': (StampDT(2026, 12, 31, 4, 5, 6, 789), lambda v: v),
        'date in dict subclass': (collections.OrderedDict(d=STAMP.date()), lambda v: v['d']),
    }


def over_the_wire(value):
    """ what a remote GUI gets back of value: to_wire, plain, JSON both ways, from_wire """
    return from_wire(wire.loads(wire.dumps(plain(to_wire(value)))))


class TestShapes(unittest.TestCase):
    def test_every_shape_comes_back_as_datetime(self):
        for name, (value, at) in shapes().items():
            with self.subTest(name):
                before = copy.deepcopy(value) if not isinstance(value, types.MappingProxyType) else dict(value)
                try:
                    back = over_the_wire(value)
                except TypeError as ex:
                    self.fail(f'{name}: not over the wire: {ex}')
                want = STAMP.date() if name.startswith('date ') else STAMP
                self.assertEqual(at(back), want)
                self.assertIs(type(at(back)), type(want), name)
                self.assertEqual(dict(value) if isinstance(value, types.MappingProxyType) else value, before,
                                 'the local value stays as it was')

    def test_plain_ones_unchanged(self):
        value = {'a': [1, 'x', None, 2.5], 't': (1, 2), 'b': b'\x01'}
        self.assertEqual(over_the_wire(value), value)


class TestCfgGetEveryArea(unittest.TestCase):
    """ cfg.get itself (cfg_port._cfg_get) for every area of the config, its value with a datetime added in each
    container form - the answer is plain data and comes back with the datetime """

    def test_every_area(self):
        areas = POPT_CFG.cfg_areas()
        self.assertGreater(len(areas), 10)
        from cfg.cfg_mirror import GUI_AREAS
        checked = 0
        for area in areas:
            if area in GUI_AREAS:
                continue
            version, value = POPT_CFG.get_area(area)
            for name, (extra, at) in shapes().items():
                with self.subTest(area=area, shape=name):
                    raw = from_wire(value)
                    if isinstance(raw, dict):
                        raw = dict(raw, gcv80_probe=extra)
                        pick = lambda v: at(v['gcv80_probe'])      # noqa: E731
                    else:
                        raw = [raw, extra]
                        pick = lambda v: at(v[1])                   # noqa: E731
                    fake = mock.Mock()
                    fake.get_area.return_value = (version, to_wire(raw))
                    with mock.patch.object(cfg_port, '_cfg', return_value=fake), \
                            mock.patch.object(cfg_port, '_epoch_now', return_value=None):
                        answer = cfg_port._cfg_get(mock.Mock(), area)
                    try:
                        back = from_wire(wire.loads(wire.dumps(plain(answer)))['value'])
                    except TypeError as ex:
                        self.fail(f'cfg.get {area} ({name}): {ex}')
                    want = STAMP.date() if name.startswith('date ') else STAMP
                    self.assertEqual(pick(back), want)
                    checked += 1
        self.assertGreater(checked, 10 * len(shapes()))


if __name__ == '__main__':
    unittest.main()
