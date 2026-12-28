"""TW-P147-8 (R78): converse_ui_port.fit sums the wire sizes of the list items instead of putting the whole picture
into wire form after each step. It must cut exactly as the long way (_fit_exact) and stay within the bound, for a
small and a big converse (tw_bloat_p147 stub, x1 .. x50) and for int keys in the link history. Calls MD<n>xxx."""
import cli  # noqa: F401
import unittest

import tw_bloat_p147 as bl
from converse import converse_ui_port as cu


def picture(factor):
    conv = bl.ConvStub(bl.BASE['conv_local'] * factor, bl.BASE['conv_remote'] * factor,
                       min(bl.BASE['conv_channels'] * factor, 32767), bl.BASE['conv_links'] * factor)
    return cu.collect(conv)


class TestFitSum(unittest.TestCase):
    def test_same_cut_as_the_long_way(self):
        for factor in (1, 5, 10, 20, 50):
            with self.subTest(factor=factor):
                pic = picture(factor)
                fast = cu.fit(pic)
                self.assertEqual(fast, cu._fit_exact(pic))
                self.assertLessEqual(cu._wire_size(fast), cu.PICTURE_MAX_BYTES)

    def test_small_limits_and_int_keys(self):
        pic = picture(5)
        pic['history'] = {n: list(v) for n, v in enumerate((pic.get('history') or {}).values())} or \
            {1: [dict(t=n, text='MD2ABC ' * 9) for n in range(400)]}
        for limit in (4000, 20000, 60000, 100000):
            with self.subTest(limit=limit):
                fast = cu.fit(pic, limit)
                self.assertEqual(fast, cu._fit_exact(pic, limit))

    def test_never_raises(self):
        for pic in (None, 'x', {}, dict(history='x', snapshot=[]), dict(history={1: 'x'}, snapshot=dict(users='x'))):
            cu.fit(pic, 10)


if __name__ == '__main__':
    unittest.main()
