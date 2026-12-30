"""
KOORDINATION>CORE-257 / SECURITY>CORE-187: the pins of this computer are no secret - bound to their place. Only in the
area gpio_cfg (under the key 'gpio_cfg', or the 'value' of an answer {'area': 'gpio_cfg', ...}): an entry pin_<n>
(one or two digits), inside it only 'pin' and 'pin_dir_in'. Every other key there is checked as everywhere; outside
the area 'pin' / pin_<n> stay secrets (counter-checks). net_admin's step-up (is a secret set?) uses the same rule.
Inventions only, no Tk.
"""
import cli  # noqa: F401  (import order)
import unittest

from core.ui_port import leaks, net_admin

R = leaks.REDACTED


def entry(pin=17):
    return {'pin': pin, 'pin_dir_in': False, 'value': False, 'remote_max_s': 60, 'remote_set': True,
            'api_token': 'tk-geheim', 'function_cfg': {'pin': 3, 'sysop_pw': 'pw'}}


def area():
    return {'pin_17': entry(17), 'pin_5': entry(5), 'remote_sensors': {'s1': {'remote_read': True, 'pin': 4}}}


def opened(e):
    """ an entry as the network gets it: pin / pin_dir_in plain, its secrets and deeper 'pin' masked """
    return dict(e, api_token=R, function_cfg={'pin': R, 'sysop_pw': R})


WANT = {'pin_17': opened(entry(17)), 'pin_5': opened(entry(5)), 'remote_sensors': {'s1': {'remote_read': True,
                                                                                           'pin': R}}}


class TestFrozen(unittest.TestCase):
    def test_the_rule_is_frozen(self):
        self.assertEqual(leaks.GPIO_AREA, 'gpio_cfg')
        self.assertEqual(leaks.GPIO_PIN_ENTRY.pattern, r'pin_\d{1,2}\Z')
        self.assertEqual(leaks.GPIO_PIN_FIELDS, frozenset(('pin', 'pin_dir_in')),
                         'a wider rule needs DEV-Security (SECURITY>CORE-187)')


class TestInTheArea(unittest.TestCase):
    def test_cfg_get_answer(self):
        answer = {'area': 'gpio_cfg', 'version': 3, 'value': area()}
        for name in ('redact', 'redact_result'):
            with self.subTest(fnc=name):
                self.assertEqual(getattr(leaks, name)(answer), {'area': 'gpio_cfg', 'version': 3, 'value': WANT})

    def test_under_the_area_key(self):
        self.assertEqual(leaks.redact_result({'gpio_cfg': area()}), {'gpio_cfg': WANT})
        self.assertEqual(leaks.redact_secrets({'gpio_cfg': area()}), {'gpio_cfg': WANT})

    def test_reveal_and_find(self):
        out, paths = leaks.reveal({'gpio_cfg': area()})
        self.assertEqual(out, {'gpio_cfg': area()})
        self.assertNotIn('gpio_cfg.pin_17', paths)
        self.assertNotIn('gpio_cfg.pin_17.pin', paths)
        self.assertIn('gpio_cfg.pin_17.api_token', paths)
        found = {p for p, _why in leaks.find_secrets({'gpio_cfg': area()})}
        self.assertFalse({'gpio_cfg.pin_17', 'gpio_cfg.pin_17.pin', 'gpio_cfg.pin_5.pin_dir_in'} & found, found)
        self.assertIn('gpio_cfg.remote_sensors.s1.pin', found)


class TestCounterChecks(unittest.TestCase):
    def test_outside_the_area_still_secret(self):
        for wrap in (lambda v: {'area': 'port_cfgs', 'value': v}, lambda v: {'other_cfg': v}, lambda v: v):
            out = leaks.redact_result(wrap(area()))
            inner = out.get('value', out.get('other_cfg', out))
            with self.subTest(out=str(out)[:80]):
                self.assertEqual(inner['pin_17'], R)
        self.assertEqual(leaks.redact_result({'pin': '4711'}), {'pin': R})

    def test_only_these_names(self):
        value = {'pin_123': {'pin': 1}, 'pin_17x': {'pin': 1}, 'pin_': {'pin': 1}}
        self.assertEqual(leaks.redact_result({'gpio_cfg': value}), {'gpio_cfg': {k: R for k in value}})
        self.assertEqual(leaks.redact_result({'gpio_cfg': {'pin': 5}}), {'gpio_cfg': {'pin': R}})

    def test_the_area_as_answer_value_only(self):
        """ 'value' opens only next to area == 'gpio_cfg', at the same level """
        nested = {'area': 'gpio_cfg', 'other': {'value': {'pin_17': entry()}}}
        self.assertEqual(leaks.redact_result(nested)['other']['value']['pin_17'], R)


class TestStepUp(unittest.TestCase):
    """ net_admin._cfg_step_up: a pin change is no secret set; a secret inside the entry still is """
    def hits(self, area_name, old, new):
        return net_admin.new_leaves(*net_admin._secret_view(area_name, old, new), net_admin._cfg_secret)

    def test_pin_change_no_secret(self):
        old, new = area(), area()
        new['pin_17']['remote_max_s'] = 30
        new['pin_22'] = {'pin': 22, 'pin_dir_in': True, 'remote_read': True}       # a new pin, no secret in it
        self.assertEqual(self.hits('gpio_cfg', old, new), [])

    def test_secret_inside_still_counts(self):
        old, new = area(), area()
        new['pin_17']['api_token'] = 'neu'
        self.assertEqual(self.hits('gpio_cfg', old, new), ['api_token'])

    def test_another_area_as_before(self):
        old, new = area(), area()
        new['pin_17']['remote_max_s'] = 30
        self.assertEqual(self.hits('port_cfgs', old, new), ['pin_17'])

    def test_unpinned_view(self):
        self.assertEqual(leaks.gpio_unpinned({'pin_17': {'pin': 17, 'pin_dir_in': True, 'x': 1}, 'y': 2}),
                         {'#17': {'x': 1}, 'y': 2})
        self.assertEqual(leaks.gpio_unpinned('x'), 'x')


if __name__ == '__main__':
    unittest.main()
