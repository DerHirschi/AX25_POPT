"""
Testwache R72 (KOORDINATION): BLIND tests of the op 'discard' against PRP_GPIO.md section 7 and 14 (R72 head
e375e9ed0), without the code. discard() drops what is collected and not sent yet (SET entries and queued PULSEs)
and sends nothing; the request already out is not touched and its answer comes as usual; rows()['wanted'] is the
number not sent. Over two real hubs (harness of test_tw_prp_gpio_spec.Mixed), the real GpioService on a fake
GPIO side (FakeRemote: 17 and 22 settable, a pulse only on 17).
"""
import cli  # noqa: F401
import importlib.util
import unittest

from tests.test_tw_prp_gpio_spec import Mixed, OPER, PI


def there():
    return importlib.util.find_spec('prp.prp_gpio.client') is not None


@unittest.skipUnless(there(), 'GpioClient not built')
class Discard(Mixed):
    test_old_pi_no_answer_nothing_switched = test_new_pi_refresh_and_switch = None

    def setUp(self):
        super().setUp()
        self.pi.register_service(1, 'GPIO', self.handler, max_digis=2)
        self.cl, self.c = self.client()
        self.c.refresh()
        self._run(rounds=20, step=10.0)

    def sent_frames(self):
        return [a for a in self.air if a[0] == 'op']

    def test_nothing_to_discard(self):
        self.assertEqual(self.c.discard(), 0)
        self.assertEqual(self.c.rows().get('wanted'), 0)

    def test_collected_dropped_request_out_kept(self):
        self.c.set_pin(17, 1, 60)          # leaves at once
        self.c.tick()
        self.c.set_pin(22, 0, 0)          # collected while the request is open
        self.c.pulse(17, 500)
        self.assertEqual(self.c.rows().get('wanted'), 2, self.c.rows())
        n_air = len(self.sent_frames())
        self.assertEqual(self.c.discard(), 2)
        self.assertEqual(len(self.sent_frames()), n_air, 'discard sends nothing')
        self.assertEqual(self.c.rows().get('wanted'), 0)
        self._run(rounds=20, step=10.0)
        self.assertIn((17, 1, 60), self.remote.writes, 'the request already out is answered as usual')
        self.assertFalse([w for w in self.remote.writes if w[0] == 22 or w[2] == 500], self.remote.writes)
        self.assertFalse(self.c.rows().get('error'), self.c.rows())

    def test_newer_value_replaces_then_discard(self):
        self.c.set_pin(17, 1, 60)
        self.c.tick()
        self.c.set_pin(22, 0, 0)
        self.c.set_pin(22, 1, 0)
        self.assertEqual(self.c.rows().get('wanted'), 1, 'a newer value for the same pin replaces the older')
        self.assertEqual(self.c.discard(), 1)

    def test_discarded_pins_lose_the_sent_mark(self):
        self.c.set_pin(17, 1, 60)
        self.c.tick()
        self.c.set_pin(22, 0, 0)
        self.c.discard()
        pins = self.c.rows().get('pins') or self.c.rows().get('rows') or []
        row = [r for r in pins if isinstance(r, dict) and r.get('bcm') == 22]
        if row:
            self.assertNotEqual(row[0].get('pending'), 'sent', row[0])

    def test_after_discard_new_click_goes_out(self):
        self.c.set_pin(17, 1, 60)
        self.c.tick()
        self.c.set_pin(22, 0, 0)
        self.c.discard()
        self._run(rounds=20, step=10.0)
        self.c.set_pin(22, 0, 0)
        self._run(rounds=20, step=10.0)
        self.assertIn((22, 0, 0), self.remote.writes, self.remote.writes)

    def test_counter_check_without_discard_second_click_goes_out(self):
        self.c.set_pin(17, 1, 60)
        self.c.tick()
        self._run(rounds=20, step=10.0)
        self.c.set_pin(22, 0, 0)
        self._run(rounds=20, step=10.0)
        self.assertIn((22, 0, 0), self.remote.writes, self.remote.writes)

    def test_after_discard_with_tick(self):
        self.c.set_pin(17, 1, 60)
        self.c.tick()
        self.c.set_pin(22, 0, 0)
        self.c.discard()
        for _ in range(20):
            self.c.tick()
            self._run(rounds=1, step=10.0)
        self.c.set_pin(22, 0, 0)
        for _ in range(20):
            self.c.tick()
            self._run(rounds=1, step=10.0)
        self.assertIn((22, 0, 0), self.remote.writes, (self.remote.writes, self.c.rows().get('error'),
                                                        self.c.rows().get('wanted')))


if __name__ == '__main__':
    unittest.main()
