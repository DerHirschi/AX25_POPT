"""
Testwache R72 (KOORDINATION): BLIND tests of the setup check rules for remote GPIO (SKIZZE_FERN_GPIO 7, form by
PLAN-WIZARD>TESTWACHE-3), without the code. core.wizard.setup_check._check_remote_gpio(prp_cfg, gpio_cfg, pairs,
has_read, own_calls) -> [Finding(level, text_key, args, fix, area)].
"""
import cli  # noqa: F401
import unittest

OWN = 'MD3PIX-7'
PEER = 'MD1ABC'


def pin(n, read=True, set_=True, max_s=600, key=None):
    return key or f'pin_{n}', {'pin': n, 'remote_read': read, 'remote_set': set_, 'remote_max_s': max_s}


def gcfg(*pins, extra=None):
    out = dict(pin(*p) if isinstance(p, tuple) else pin(p) for p in pins)
    out.update(extra or {})
    return out


class Rules(unittest.TestCase):
    def run_check(self, prp=None, gpio=None, pairs=((OWN, PEER),), has_read=lambda c: True, own=(OWN,)):
        from core.wizard import setup_check as sc
        prp = {'ui_gpio_enabled': True, 'ui_enabled': True} if prp is None else prp
        self.sc = sc
        out = sc._check_remote_gpio(prp, gpio if gpio is not None else gcfg(17), pairs, has_read, own)
        return out

    def keys(self, out):
        return [f.text_key for f in out]

    def test_service_off_nothing(self):
        for v in (False, None, 1, 'true'):
            with self.subTest(v=v):
                self.assertEqual(self.run_check(prp={'ui_gpio_enabled': v, 'ui_enabled': False},
                                                gpio=gcfg((5, True, True, 0)), pairs=[]), [])

    def test_all_fine_nothing(self):
        self.assertEqual(self.run_check(), [])

    def test_ui_off(self):
        for v in (False, None, 1):
            with self.subTest(v=v):
                out = self.run_check(prp={'ui_gpio_enabled': True, 'ui_enabled': v})
                f = [x for x in out if x.text_key == 'wz_ck_rgpio_ui_off']
                self.assertEqual(len(f), 1, out)
                self.assertEqual((f[0].level, f[0].area, tuple(f[0].args)), (self.sc.LEVEL_WARN, 'prp', ()))

    def test_no_key(self):
        asked = []
        out = self.run_check(pairs=[], has_read=lambda c: asked.append(c) or False)
        self.assertEqual(self.keys(out), ['wz_ck_rgpio_no_key'])
        self.assertEqual((out[0].level, out[0].area), (self.sc.LEVEL_WARN, 'prp'))
        self.assertEqual(asked, [], 'has_read not asked without pairs')

    def test_pairs_unknown_says_nothing(self):
        self.assertEqual(self.run_check(pairs=None, has_read=lambda c: False), [])

    def test_no_right_only_if_all_false(self):
        asked = []
        out = self.run_check(pairs=[(OWN, PEER), (OWN, 'MD2XYZ')], has_read=lambda c: asked.append(c) or False)
        self.assertEqual(self.keys(out), ['wz_ck_rgpio_no_right'])
        self.assertEqual((out[0].level, out[0].area), (self.sc.LEVEL_WARN, 'gpio'))
        self.assertNotIn(OWN, asked, 'the own call is never asked')
        self.assertEqual(sorted(set(asked)), ['MD1ABC', 'MD2XYZ'])

    def test_no_right_not_with_one_true_none_or_exception(self):
        def boom(c):
            raise RuntimeError('x')
        for hr in (lambda c: c == PEER, lambda c: None, boom, None):
            with self.subTest(hr=hr):
                out = self.run_check(pairs=[(OWN, PEER), (OWN, 'MD2XYZ')], has_read=hr)
                self.assertNotIn('wz_ck_rgpio_no_right', self.keys(out))

    def test_no_right_needs_a_peer_asked(self):
        out = self.run_check(pairs=[(OWN, OWN)], has_read=lambda c: False)
        self.assertNotIn('wz_ck_rgpio_no_right', self.keys(out))

    def test_unlimited(self):
        out = self.run_check(gpio=gcfg((17, True, True, 0), (5, True, True, 0), 22))
        f = [x for x in out if x.text_key == 'wz_ck_rgpio_unlimited']
        self.assertEqual(len(f), 1, out)
        self.assertEqual((f[0].level, f[0].area, tuple(f[0].args)), (self.sc.LEVEL_INFO, 'gpio', ('5, 17',)))

    def test_unlimited_more_than_four(self):
        out = self.run_check(gpio=gcfg(*[(n, True, True, 0) for n in (13, 5, 6, 12, 20, 21)]))
        f = [x for x in out if x.text_key == 'wz_ck_rgpio_unlimited']
        self.assertEqual(tuple(f[0].args), ('5, 6, 12, 13 (+2)',))

    def test_unlimited_only_exact(self):
        for p in ((17, False, True, 0), (17, True, False, 0), (17, 1, True, 0), (17, True, 'yes', 0),
                  (17, True, True, '0'), (17, True, True, False), (17, True, True, 0.0), (17, True, True, 5)):
            with self.subTest(p=p):
                out = self.run_check(gpio=gcfg(p))
                self.assertNotIn('wz_ck_rgpio_unlimited', self.keys(out))

    def test_pin_as_digit_text_and_odd_entries(self):
        g = {'a': {'pin': '7', 'remote_read': True, 'remote_set': True, 'remote_max_s': 0},
             'b': {'pin': 'x', 'remote_read': True, 'remote_set': True, 'remote_max_s': 0},
             'remote_sensors': [1, 2], 'c': None, 'd': 'text'}
        out = self.run_check(gpio=g)
        f = [x for x in out if x.text_key == 'wz_ck_rgpio_unlimited']
        self.assertEqual([tuple(x.args) for x in f], [('7',)])

    def test_order(self):
        out = self.run_check(prp={'ui_gpio_enabled': True, 'ui_enabled': False}, pairs=[],
                             gpio=gcfg((17, True, True, 0)))
        self.assertEqual(self.keys(out), ['wz_ck_rgpio_ui_off', 'wz_ck_rgpio_no_key', 'wz_ck_rgpio_unlimited'])

    def test_texts_in_all_languages(self):
        from cfg import string_tab as st
        tab = getattr(st, 'STR_TABLE', None)
        if not isinstance(tab, dict):
            self.skipTest('string table not reachable')
        for key in ('wz_ck_rgpio_ui_off', 'wz_ck_rgpio_no_right', 'wz_ck_rgpio_unlimited', 'wz_ck_rgpio_no_key'):
            with self.subTest(key=key):
                self.assertIn(key, tab)
                self.assertTrue(all(isinstance(t, str) and t for t in tab[key]), tab[key])

    def test_never_raises_on_junk(self):
        for prp, g in (({'ui_gpio_enabled': True}, None), ({'ui_gpio_enabled': True}, []),
                       ({'ui_gpio_enabled': True}, {'x': {'pin': None}})):
            with self.subTest(g=g):
                from core.wizard import setup_check as sc
                sc._check_remote_gpio(prp, g, [(OWN, PEER)], lambda c: True, (OWN,))


if __name__ == '__main__':
    unittest.main()
