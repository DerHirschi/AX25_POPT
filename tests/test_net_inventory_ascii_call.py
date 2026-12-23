"""H48F-CORE-7 (Testwache): the inventory call rule let Unicode through - 'MD1ABC-²' raised in int() and broke
check_batch and the whole pull of a tick, 'md1ıab' became MD1IAB. Now ASCII only; a broken entry or batch is
dropped and counted, the rest goes on. Calls invented."""
import unittest
from unittest import mock

from core.net_inventory.inventory import NetInventory
from core.net_inventory.memory_store import MemoryStore
from core.net_inventory import validate
from core.net_inventory.validate import check_batch, normalize_call

T0 = 1798000000.0


def nr(call):
    return dict(call=call, src='NR', typ='NODE', ts=T0, port=1, how='node')


class AsciiCallTest(unittest.TestCase):
    def test_unicode_is_no_call(self):
        for raw in ('MD1ABC-²', 'MD1ABC-١', 'MD1ABC-１', 'md1ıab', 'MD1ſA', 'MßD1', 'ＭD1ABC'):
            self.assertEqual(normalize_call(raw), '', ascii(raw))

    def test_ascii_calls_unchanged(self):
        for raw, want in (('md1abc-7', 'MD1ABC-7'), ('MD1ABC-00', 'MD1ABC'), ('FRNOD', 'FRNOD')):
            self.assertEqual(normalize_call(raw), want)
        for raw in ('MD1ABC-015', 'MD1ABC-', 'MD1ABC-16'):
            self.assertEqual(normalize_call(raw), '', raw)

    def test_batch_keeps_the_rest(self):
        res = check_batch(dict(time=T0, src='NR', sights=[nr('MD1ABC-²'), nr('MD2DEF')],
                               links=[dict(a='MD2DEF', b='MD3GHI-²', kind='nr_neighbour', ts=T0)]), T0)
        self.assertEqual([s['call'] for s in res.sights], ['MD2DEF'])
        self.assertEqual((res.links, res.rejected['call']), ([], 2))

    def test_an_entry_that_raises_is_dropped_alone(self):
        real = validate.check_sight

        def boom(entry, *args):
            if entry['call'] == 'MD1BAD':
                raise ValueError('broken')
            return real(entry, *args)
        with mock.patch.object(validate, 'check_sight', side_effect=boom):
            res = check_batch(dict(time=T0, src='NR', sights=[nr('MD1BAD'), nr('MD2DEF')], links=[]), T0)
        self.assertEqual(([s['call'] for s in res.sights], res.rejected['format']), (['MD2DEF'], 1))

    def test_pull_goes_on_with_the_next_source(self):
        inv = NetInventory(MemoryStore(), cfg=dict(enabled=True), clock=lambda: T0, sleep=mock.Mock())
        inv.register_source('ARF', lambda: [dict(time=T0, src='ARF', sights=[dict(nr('MD1ABC-²'), src='ARF',
                                                                                 how='pos')])])
        inv.register_source('NR', lambda: [dict(time=T0, src='NR', sights=[nr('MD2DEF')], links=[])])
        inv.pull()
        self.assertEqual(inv.counts['accepted'], 1)

    def test_a_batch_that_raises_stops_no_other_source(self):
        inv = NetInventory(MemoryStore(), cfg=dict(enabled=True), clock=lambda: T0, sleep=mock.Mock())
        inv.register_source('ARF', lambda: [dict(time=T0, src='ARF', sights=[], links=[])])
        inv.register_source('NR', lambda: [dict(time=T0, src='NR', sights=[nr('MD2DEF')], links=[])])
        real = inv._accept

        def accept(batch, src, *args):
            if src == 'ARF':
                raise RuntimeError('broken')
            return real(batch, src, *args)
        with mock.patch.object(inv, '_accept', side_effect=accept), self.assertLogs('PoPT', 'WARNING'):
            inv.pull()
        self.assertEqual((inv.counts['accepted'], inv.counts['rejected:batch_error']), (1, 1))


if __name__ == '__main__':
    unittest.main()
