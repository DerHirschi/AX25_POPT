import cli  # noqa: F401  (import order: avoids circular imports)
"""APRS monitor filter (PRIO 23 G3, Tk-free): calls with wildcards, type, source, port, digi, text,
regex with limits; invented calls MD<n>xxx."""
import time
import unittest

from ax25aprs.aprs_mon_filter import APRSMonFilter, MAX_REGEX_LEN, PACK_TYPES, check_regex, \
    getNew_mon_filter_cfg, normalize_mon_filter_cfg, pack_source, pack_type


def pack(frm='MD3ABC', to='APDR16', port='1', fmt='uncompressed', path=('MD1DIG*', 'WIDE2-1'), **kw):
    out = {'from': frm, 'to': to, 'port_id': port, 'format': fmt, 'path': list(path),
           'raw': f'{frm}>{to},{",".join(path)}:!5130.00N/00730.00E>Test', 'comment': 'Test'}
    out.update(kw)
    return out


class TestTypes(unittest.TestCase):
    def test_pack_type(self):
        self.assertEqual(pack_type(pack()), 'pos')
        self.assertEqual(pack_type(pack(fmt='mic-e')), 'pos')
        self.assertEqual(pack_type(pack(fmt='uncompressed', weather={'temperature': 5})), 'wx')
        self.assertEqual(pack_type(pack(fmt='message')), 'msg')
        self.assertEqual(pack_type(pack(fmt='bulletin')), 'msg')
        self.assertEqual(pack_type(pack(fmt='object')), 'obj')
        self.assertEqual(pack_type(pack(fmt='item')), 'obj')
        self.assertEqual(pack_type(pack(fmt='status')), 'status')
        self.assertEqual(pack_type(pack(fmt='telemetry-message')), 'telem')
        self.assertEqual(pack_type(pack(fmt='beacon')), 'other')
        self.assertEqual(pack_type(None), 'other')
        self.assertEqual(pack_source(pack(port='I-NET')), 'is')
        self.assertEqual(pack_source(pack()), 'rf')


class TestFilter(unittest.TestCase):
    def test_default_lets_everything_through(self):
        flt = APRSMonFilter()
        self.assertFalse(flt.is_active())
        self.assertTrue(flt.matches(pack()))
        self.assertFalse(flt.matches(None))
        self.assertEqual(normalize_mon_filter_cfg(None), getNew_mon_filter_cfg())

    def test_calls_wildcards_to_object_addressee(self):
        flt = APRSMonFilter({'calls': 'md1*, MD2A?C'})
        self.assertTrue(flt.is_active())
        self.assertTrue(flt.matches(pack(frm='MD1XYZ-9')))
        self.assertTrue(flt.matches(pack(frm='MD2ABC')))
        self.assertFalse(flt.matches(pack(frm='MD2ABCD')))
        self.assertFalse(flt.matches(pack(frm='MD3ABC')))
        self.assertTrue(flt.matches(pack(frm='MD3ABC', to='MD1AAA')))
        self.assertTrue(flt.matches(pack(frm='MD3ABC', fmt='object', object_name='MD1OBJ')))
        self.assertTrue(flt.matches(pack(frm='MD3ABC', fmt='message', addresse='MD2AXC   ')))

    def test_types_source_port(self):
        flt = APRSMonFilter({'types': ['wx', 'msg'], 'source': 'is'})
        self.assertFalse(flt.matches(pack(port='I-NET')))                   # position
        self.assertTrue(flt.matches(pack(port='I-NET', weather={'temperature': 1})))
        self.assertFalse(flt.matches(pack(port='1', weather={'temperature': 1})))
        flt = APRSMonFilter({'port': '2'})
        self.assertFalse(flt.matches(pack(port='1')))
        self.assertTrue(flt.matches(pack(port='2')))
        self.assertTrue(flt.matches(pack(port=2)))

    def test_digi_ignores_used_star(self):
        flt = APRSMonFilter({'digi': 'MD1DIG'})
        self.assertTrue(flt.matches(pack()))
        self.assertFalse(flt.matches(pack(path=('WIDE1-1',))))
        self.assertTrue(APRSMonFilter({'digi': 'WIDE2*'}).matches(pack()))
        self.assertFalse(APRSMonFilter({'digi': 'WIDE3*'}).matches(pack(path=())))

    def test_text_and_regex(self):
        self.assertTrue(APRSMonFilter({'text': 'test'}).matches(pack()))
        self.assertFalse(APRSMonFilter({'text': 'nope'}).matches(pack()))
        self.assertTrue(APRSMonFilter({'text': '5130', 'regex': False}).matches(pack()))      # RAW
        self.assertTrue(APRSMonFilter({'text': r'^Test$|51\d\d\.', 'regex': True}).matches(pack()))
        flt = APRSMonFilter({'text': '(', 'regex': True})
        self.assertEqual(flt.error, 'invalid')
        self.assertTrue(flt.matches(pack()))                                 # unusable criterion ignored

    def test_regex_limits(self):
        self.assertEqual(check_regex('a' * (MAX_REGEX_LEN + 1))[1], 'too_long')
        for bad in ('(a+)+$', '(.*)*x', '(x|y+){2,}', '(\\w*)+'):
            self.assertEqual(check_regex(bad)[1], 'nested', bad)
        self.assertEqual(check_regex('(ab)+')[1], '')
        # a long hay is only scanned at the start, the check is quick
        flt = APRSMonFilter({'text': 'zzz', 'regex': True})
        big = pack(comment='a' * 100000)
        start = time.monotonic()
        self.assertFalse(flt.matches(big))
        self.assertLess(time.monotonic() - start, 0.05)

    def test_normalize(self):
        cfg = normalize_mon_filter_cfg({'calls': ['md1aa', 'MD1AA', ' '], 'types': ['wx', 'bad'],
                                        'source': 'x', 'port': 3, 'regex': 1, 'tables': 0})
        self.assertEqual(cfg['calls'], 'MD1AA')
        self.assertEqual(cfg['types'], ['wx'])
        self.assertEqual(cfg['source'], 'all')
        self.assertEqual(cfg['port'], '3')
        self.assertTrue(cfg['regex'])
        self.assertFalse(cfg['tables'])
        flt = APRSMonFilter({'calls': 'MD1AA', 'tables': False})
        self.assertFalse(flt.applies_to_tables())
        self.assertTrue(flt.applies_to_monitor())
        self.assertEqual(set(PACK_TYPES), {'pos', 'wx', 'msg', 'obj', 'status', 'telem', 'other'})


if __name__ == '__main__':
    unittest.main()
