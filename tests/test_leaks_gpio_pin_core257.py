"""
KOORDINATION>CORE-257 (TESTBBS F1, R82): leaks.SECRET_KEY took '..._pin' as a PIN code - parm_dcd_gpio_pin and
parm_ptt_gpio_pin (BCM numbers of a port) came to the remote GUI as '***', its port page refused every save.
1. NOT_SECRET_KEYS: exactly these two keys are no secret (the whole key, any case); every other '..pin..' key stays a
   secret - no looser pattern. The list is frozen here: each new key needs DEV-Security.
   The same for the address rule (DEV-GUI-2's addendum): NOT_ADDR_KEYS - the AXIP numbers and switches, the Telnet
   settings dict parm_telnet (the redact goes down into it: a secret or address key inside stays masked) and its
   limits per IP. Every other axip / telnet / ip / host key stays an address.
2. Safety net: a '***' a remote client sends back is never stored - cfg.set (origin net) keeps the stored value,
   cfg.patch refuses the mark. Inventions only.
"""
import cli  # noqa: F401  (import order)
import unittest

from core.ui_port import cfg_port, leaks

R = leaks.REDACTED
GPIO = {'parm_dcd_gpio_pin': 17, 'parm_ptt_gpio_pin': -1}
# keys the pattern takes for a secret and that stay one (a PIN code, or no exact GPIO key)
STAY = ('pin', 'PIN', 'pin_code', 'sysop_pin', 'stat_parm_pin', 'parm_dcd_gpio_pin_x', 'x_parm_ptt_gpio_pin',
        'parm_gpio_pin', 'gpio_pin', 'tls_pin', 'pw', 'password', 'token')


class TestNotSecret(unittest.TestCase):
    def test_the_list_is_frozen(self):
        self.assertEqual(leaks.NOT_SECRET_KEYS, frozenset(('parm_dcd_gpio_pin', 'parm_ptt_gpio_pin')),
                         'a new key without a secret needs DEV-Security (KOORDINATION>CORE-257)')

    def test_gpio_pins_are_no_secret(self):
        for key in ('parm_dcd_gpio_pin', 'parm_ptt_gpio_pin', 'PARM_PTT_GPIO_PIN', 'Parm_Dcd_Gpio_Pin'):
            with self.subTest(key=key):
                self.assertIsNone(leaks.SECRET_KEY.search(key))

    def test_every_other_pin_stays_a_secret(self):
        for key in STAY:
            with self.subTest(key=key):
                self.assertTrue(leaks.SECRET_KEY.search(key))
        self.assertIsNone(leaks.SECRET_KEY.search('pinned'))        # as before: a word with 'pin' inside

    def test_the_answers_for_the_net(self):
        port = dict(GPIO, parm_T3=180, pin_code='4711', parm_dcd_gpio_pin_x=3)
        want = dict(GPIO, parm_T3=180, pin_code=R, parm_dcd_gpio_pin_x=R)
        for name in ('redact', 'redact_result', 'redact_secrets'):
            with self.subTest(fnc=name):
                self.assertEqual(getattr(leaks, name)({'0': port}), {'0': want})
        out, paths = leaks.reveal({'0': port})
        self.assertEqual(out, {'0': port})
        self.assertEqual(sorted(paths), ['0.parm_dcd_gpio_pin_x', '0.pin_code'], 'the GPIO pins are no secret read')
        self.assertEqual(leaks.find_secrets({'0': GPIO}), [])

    def test_net_admin_secret_check_agrees(self):
        from core.ui_port import net_admin
        check = net_admin._cfg_secret
        self.assertFalse(check('parm_dcd_gpio_pin'))
        self.assertTrue(check('pin_code'))


AXIP = {'parm_axip_i_dupe_s': 0, 'parm_axip_block_after': 30, 'parm_axip_block_for': 60,
        'parm_axip_block_answer_s': 30, 'parm_axip_Multicast': False, 'parm_axip_watch': True,
        'parm_axip_watch_block': False}
ADDR_STAY = ('parm_axip_add', 'axip_add', 'parm_axip_host', 'telnet_host', 'host', 'ip', 'ip_add', 'parm_telnet_x',
             'telnet', 'remote_ip', 'max_per_ip_x')


class TestNotAddress(unittest.TestCase):
    def test_the_list_is_frozen(self):
        self.assertEqual(leaks.NOT_ADDR_KEYS, frozenset((
            'parm_axip_i_dupe_s', 'parm_axip_block_after', 'parm_axip_block_for', 'parm_axip_block_answer_s',
            'parm_axip_multicast', 'parm_axip_watch', 'parm_axip_watch_block', 'parm_telnet', 'max_per_ip',
            'takeover_same_ip')), 'a new key without an address needs DEV-Security (KOORDINATION>CORE-257)')

    def test_no_address_and_every_other_stays(self):
        for key in list(AXIP) + ['parm_telnet', 'max_per_ip', 'takeover_same_ip']:
            with self.subTest(key=key):
                self.assertIsNone(leaks.ADDR_KEY.search(key))
        for key in ADDR_STAY:
            with self.subTest(key=key):
                self.assertTrue(leaks.ADDR_KEY.search(key))

    def test_the_telnet_dict_opens_but_its_secrets_stay(self):
        telnet = {'max_sessions': 10, 'max_per_ip': 3, 'takeover_same_ip': True, 'banner': 'Welcome',
                  'link_ports': 'all', 'sysop_pw': 'geheim', 'bind_host': '192.0.2.9', 'api_token': 'tk'}
        port = dict(AXIP, parm_telnet=telnet, parm_axip_add='203.0.113.4')
        want_telnet = dict(telnet, sysop_pw=R, bind_host=R, api_token=R)
        for name in ('redact', 'redact_result'):
            with self.subTest(fnc=name):
                self.assertEqual(getattr(leaks, name)({'1': port}),
                                 {'1': dict(AXIP, parm_telnet=want_telnet, parm_axip_add=R)})
        self.assertEqual(leaks.redact_secrets({'1': port})['1']['parm_telnet'],
                         dict(telnet, sysop_pw=R, api_token=R))       # addresses stay there (WEB>CORE-20)


class TestMarkNeverStored(unittest.TestCase):
    """ step 2: what went to the net as '***' never comes back as a value """
    STORED = {0: dict(GPIO, parm_T3=180, pin_code='4711'), 1: dict(GPIO, parm_T3=180)}

    def test_cfg_set_keeps_the_stored_value(self):
        new = {0: dict(parm_dcd_gpio_pin=R, parm_ptt_gpio_pin=R, parm_T3=177, pin_code=R), 1: dict(GPIO, parm_T3=9)}
        self.assertEqual(cfg_port._keep_redacted(new, self.STORED),
                         {0: dict(GPIO, parm_T3=177, pin_code='4711'), 1: dict(GPIO, parm_T3=9)})

    def test_cfg_set_nested_telnet_mark_kept(self):
        stored = {1: {'parm_telnet': {'sysop_pw': 'geheim', 'max_per_ip': 3, 'bind_host': '192.0.2.9'}}}
        new = {1: {'parm_telnet': {'sysop_pw': R, 'max_per_ip': 5, 'bind_host': R}}}
        self.assertEqual(cfg_port._keep_redacted(new, stored),
                         {1: {'parm_telnet': {'sysop_pw': 'geheim', 'max_per_ip': 5, 'bind_host': '192.0.2.9'}}})
        with self.assertRaises(cfg_port.PatchError):
            cfg_port.apply_patch(stored, {'1.parm_telnet': {'sysop_pw': R, 'max_per_ip': 5}})

    def test_cfg_set_mark_without_a_stored_value_refused(self):
        with self.assertRaises(cfg_port.RedactedLeft):
            cfg_port._keep_redacted({2: {'parm_ptt_gpio_pin': R}}, self.STORED)

    def test_cfg_patch_refuses_the_mark(self):
        for path in ('0.parm_ptt_gpio_pin', '0.pin_code', '0'):
            with self.subTest(path=path):
                with self.assertRaises(cfg_port.PatchError):
                    cfg_port.apply_patch(self.STORED, {path: R if path != '0' else {'parm_dcd_gpio_pin': R}})
        self.assertEqual(cfg_port.apply_patch(self.STORED, {'0.parm_ptt_gpio_pin': 4})[0]['parm_ptt_gpio_pin'], 4)


if __name__ == '__main__':
    unittest.main()
