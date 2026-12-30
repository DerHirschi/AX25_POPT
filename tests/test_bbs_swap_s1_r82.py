""" PRIO 185 / plan BBS B, S1: SWAP rules (bbs/bbs_swap.py) - check, first matching rule, '*' only at the end,
the BID and the sender never change, once per mail, transit per rule, the config check names invalid rules. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest

from bbs import bbs_swap as sw
from bbs import bbs_cfg_check as cc


def rule(**kw):
    r = sw.getNew_BBS_SWAP_cfg()
    r.update(kw)
    return r


def mail(**kw):
    m = dict(message_type='P', sender='MD3ABC', sender_bbs='MD3BBS.#AA.DEU.EU', receiver='MD5XYZ',
             recipient_bbs='MD2BBS', bid='12345MD3BBS')
    m.update(kw)
    return m


class TestCheck(unittest.TestCase):
    def test_default_rule_is_invalid_until_filled(self):
        self.assertEqual(sw.check_swap_rule(sw.getNew_BBS_SWAP_cfg()), 'bbs_err_swap_nothing')
        self.assertEqual(sw.check_swap_rule(rule(new_via='MD2BBS.#SAA.DEU.EU')), 'bbs_err_swap_all')
        self.assertEqual(sw.check_swap_rule(rule(via='MD2BBS', new_via='MD2BBS.#SAA.DEU.EU')), '')

    def test_star_only_at_the_end(self):
        for bad in ('*', 'MD*BBS', '*BBS', 'MD2**', 'MD 2'):
            with self.subTest(bad=bad):
                self.assertEqual(sw.check_swap_rule(rule(to_call=bad, new_to='ALLE')), 'bbs_err_swap_pattern')
        for good in ('ALLE', 'MD*', 'TEST'):
            with self.subTest(good=good):
                self.assertEqual(sw.check_swap_rule(rule(to_call=good, new_to='ALLE')), '')

    def test_bad_new_values(self):
        self.assertEqual(sw.check_swap_rule(rule(to_call='A', new_to='TOO-LONG-X')), 'bbs_err_swap_new_to')
        self.assertEqual(sw.check_swap_rule(rule(to_call='A', new_via='MD2BBS..EU')), 'bbs_err_swap_new_via')
        self.assertEqual(sw.check_swap_rule(rule(to_call='A', new_to='AL\rLE')), 'bbs_err_swap_control')
        self.assertEqual(sw.check_swap_rule(rule(msg_typ='T', to_call='A', new_to='B')), 'bbs_err_swap_typ')
        self.assertEqual(sw.check_swap_rule('x'), 'bbs_err_swap_rule')

    def test_tab_check(self):
        self.assertEqual(sw.check_swap_tab([]), [])
        self.assertEqual(sw.check_swap_tab(None), [])
        self.assertEqual(sw.check_swap_tab({}), [(-1, 'bbs_err_swap_tab')])
        self.assertEqual(sw.check_swap_tab([rule(to_call='A', new_to='B'), rule()]), [(1, 'bbs_err_swap_nothing')])
        self.assertEqual(sw.check_swap_tab([rule(to_call='A', new_to='B')] * (sw.SWAP_RULES_MAX + 1)),
                         [(-1, 'bbs_err_swap_many')])

    def test_config_check_names_the_rule(self):
        cfg = {'swap_tab': [rule(to_call='A', new_to='B'), rule(to_call='*', new_to='B')]}
        errors, _warnings = cc.check_all(cfg, {})
        self.assertIn(('swap_tab.1', 'bbs_err_swap_pattern', ''), errors)
        self.assertNotIn('swap_tab.0', [e[0] for e in errors])
        errors, _warnings = cc.check_all({'swap_tab': []}, {})
        self.assertFalse([e for e in errors if e[0].startswith('swap_tab')])

    def test_new_config_has_an_empty_tab(self):
        from cfg.default_config import getNew_BBS_cfg
        self.assertEqual(getNew_BBS_cfg().get('swap_tab'), [])


class TestApply(unittest.TestCase):
    def test_complete_the_address(self):
        tab = [rule(via='MD2BBS', new_via='MD2BBS.#SAA.DEU.EU')]
        new, index = sw.apply_swap(mail(), tab)
        self.assertEqual(index, 0)
        self.assertEqual(new['recipient_bbs'], 'MD2BBS.#SAA.DEU.EU')
        self.assertTrue(new['swapped'])
        # the first part matches a full address too - the result is the same, so no second swap
        again, index = sw.apply_swap(mail(recipient_bbs='MD2BBS.#SAA.DEU.EU'), tab)
        self.assertIsNone(index)

    def test_distribution_and_case(self):
        tab = [rule(msg_typ='B', to_call='ALLE', via='DL', new_via='DEU')]
        new, index = sw.apply_swap(mail(message_type='b', receiver='alle', recipient_bbs='dl'), tab)
        self.assertEqual((index, new['recipient_bbs'], new['receiver']), (0, 'DEU', 'alle'))
        self.assertIsNone(sw.apply_swap(mail(message_type='P', receiver='ALLE', recipient_bbs='DL'), tab)[1])

    def test_first_matching_rule_only(self):
        tab = [rule(to_call='MD5*', new_to='MD6AAA'), rule(to_call='MD5XYZ', new_to='MD7BBB')]
        new, index = sw.apply_swap(mail(), tab)
        self.assertEqual((index, new['receiver']), (0, 'MD6AAA'))

    def test_invalid_rule_is_skipped(self):
        tab = [rule(to_call='*', new_to='MD6AAA'), rule(to_call='MD5XYZ', new_to='MD7BBB')]
        new, index = sw.apply_swap(mail(), tab)
        self.assertEqual((index, new['receiver']), (1, 'MD7BBB'))

    def test_bid_sender_and_rest_never_change(self):
        tab = [rule(to_call='MD5XYZ', new_to='MD6AAA', new_via='MD9BBS')]
        old = mail(subject='hello', rlines='R:261230/0400Z @:MD3BBS')
        new, _index = sw.apply_swap(old, tab)
        for key in ('bid', 'sender', 'sender_bbs', 'subject', 'rlines', 'message_type'):
            self.assertEqual(new[key], old[key], key)
        self.assertNotIn('swapped', old)                        # the original dict is not changed

    def test_once_per_mail(self):
        tab = [rule(to_call='MD5XYZ', new_to='MD6AAA'), rule(to_call='MD6AAA', new_to='MD5XYZ')]
        new, index = sw.apply_swap(mail(), tab)
        self.assertEqual(index, 0)
        self.assertIsNone(sw.apply_swap(new, tab)[1])           # the ping-pong rule does not apply

    def test_from_matches_sender_or_its_bbs(self):
        tab = [rule(from_call='MD3BBS', new_to='MD6AAA')]
        self.assertEqual(sw.apply_swap(mail(), tab)[1], 0)
        tab = [rule(from_call='MD3A*', new_to='MD6AAA')]
        self.assertEqual(sw.apply_swap(mail(), tab)[1], 0)
        tab = [rule(from_call='MD4ABC', new_to='MD6AAA')]
        self.assertIsNone(sw.apply_swap(mail(), tab)[1])

    def test_transit_per_rule(self):
        tab = [rule(to_call='MD5XYZ', new_to='MD6AAA', transit=False)]
        self.assertEqual(sw.apply_swap(mail(), tab, transit=False)[1], 0)
        self.assertIsNone(sw.apply_swap(mail(), tab, transit=True)[1])
        tab[0]['transit'] = True
        self.assertEqual(sw.apply_swap(mail(), tab, transit=True)[1], 0)

    def test_no_change_is_no_swap(self):
        tab = [rule(to_call='MD5XYZ', new_to='MD5XYZ')]
        new, index = sw.apply_swap(mail(), tab)
        self.assertIsNone(index)
        self.assertNotIn('swapped', new)

    def test_odd_input(self):
        self.assertEqual(sw.apply_swap(None, []), (None, None))
        self.assertIsNone(sw.apply_swap(mail(), None)[1])
        self.assertIsNone(sw.apply_swap(mail(), 'x')[1])
        self.assertIsNone(sw.apply_swap({}, [rule(to_call='A', new_to='B')])[1])


if __name__ == '__main__':
    unittest.main()
