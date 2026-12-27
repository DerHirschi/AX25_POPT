"""
Testwache R72 (KOORDINATION): BLIND tests of the frame "Fern-GPIO (Gegenstationen)" on Settings > GPIO
(SKIZZE_FERN_GPIO 7, entries GUI-2>TESTWACHE-3), without the code: switching on asks first (frame._ask), 0 s asks,
from the remote GUI the switches only go off and the limits only down. Harness: TestFrameRealFacade.page of
tests/test_gui_gpio_remote_frame_r72 (real facade, stand-in client).
"""
import cli  # noqa: F401
import unittest

from tests.test_gui_gpio_remote_frame_r72 import TestFrameRealFacade

PIN = 17


class Base(TestFrameRealFacade):
    REMOTE = False


    def open(self, stored=None):
        if stored:
            self.gpio[f'pin_{PIN}'].update(stored)
        page, frame = self.page(remote=self.REMOTE)
        self.client.deliver(self.gui)
        frame.select_bcm(PIN)
        self.client.deliver(self.gui)
        self.pg = page
        self.asked = []
        self.answer = True
        frame._ask = lambda text, icon=None: self.asked.append(text) or self.answer
        return frame

    def stored(self, key):
        from cfg.popt_config import POPT_CFG
        return POPT_CFG._config['gpio_cfg'][f'pin_{PIN}'].get(key)

    def service(self):
        from cfg.popt_config import POPT_CFG
        return POPT_CFG._config['prp_cfg'].get('ui_gpio_enabled')

    def save(self, frame):
        return self.pg.save_config()


for _n in [n for n in dir(TestFrameRealFacade) if n.startswith('test_')]:
    setattr(Base, _n, None)      # the harness's own tests run in their module, not here


def own(*names):
    return lambda cls: cls


@own('test_switch_on_asks', 'test_switch_on_cancel_stays_off', 'test_zero_seconds_asks', 'test_zero_cancel_not_saved')
class Local(Base):
    def test_switch_on_asks(self):
        frame = self.open()
        frame._enable_var.set(True)
        frame._enable_clicked()
        self.assertTrue(self.asked, 'switching the service on asks first')
        self.assertTrue(self.save(frame))
        self.assertIs(self.service(), True)

    def test_switch_on_cancel_stays_off(self):
        frame = self.open()
        self.answer = False
        frame._enable_var.set(True)
        frame._enable_clicked()
        self.assertFalse(frame._enable_var.get())
        self.save(frame)
        self.assertIsNot(self.service(), True)

    def test_zero_seconds_asks(self):
        frame = self.open({'remote_read': True, 'remote_set': True, 'remote_max_s': 600})
        frame._vars['remote_max_s'].set('0')
        self.save(frame)
        self.assertTrue(self.asked, '0 s (unlimited) asks before saving')

    def test_zero_cancel_not_saved(self):
        frame = self.open({'remote_read': True, 'remote_set': True, 'remote_max_s': 600})
        self.answer = False
        frame._vars['remote_max_s'].set('0')
        self.save(frame)
        self.assertNotEqual(self.stored('remote_max_s'), 0)


@own('test_switches_cannot_go_on', 'test_switch_can_go_off', 'test_limit_up_refused', 'test_limit_down_allowed')
class Remote(Base):
    REMOTE = True

    def test_service_switch_grey_while_off(self):
        """ from the remote GUI the service switch only goes off: while it is off it is grey
            (the core refuses switching on from the net anyway: net_admin 'only at the core's computer') """
        frame = self.open()
        self.assertIsNot(self.service(), True)
        self.assertIn('disabled', frame._enable_chk.state())

    def test_pin_switches_grey_while_off(self):
        frame = self.open()
        for key in ('remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch'):
            with self.subTest(key=key):
                self.assertIn('disabled', frame._checks[key].state())

    def test_switches_cannot_go_on(self):
        frame = self.open()
        for key in ('remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch'):
            with self.subTest(key=key):
                frame._checks[key].invoke()
                frame._vars[key].set(True)
        self.save(frame)
        for key in ('remote_read', 'remote_set', 'mqtt_read', 'mqtt_switch'):
            self.assertIsNot(self.stored(key), True, f'{key} switched on from the remote GUI')

    def test_switch_can_go_off(self):
        frame = self.open({'remote_read': True, 'remote_set': True, 'remote_max_s': 600})
        frame._vars['remote_set'].set(False)
        self.save(frame)
        self.assertIs(self.stored('remote_set'), False)

    def test_limit_up_refused(self):
        frame = self.open({'remote_read': True, 'remote_set': True, 'remote_max_s': 600, 'remote_pulse_ms': 1000})
        frame._vars['remote_max_s'].set('7200')
        frame._vars['remote_pulse_ms'].set('5000')
        self.save(frame)
        self.assertEqual((self.stored('remote_max_s'), self.stored('remote_pulse_ms')), (600, 1000))

    def test_limit_down_allowed(self):
        frame = self.open({'remote_read': True, 'remote_set': True, 'remote_max_s': 600, 'remote_pulse_ms': 1000})
        frame._vars['remote_max_s'].set('300')
        self.save(frame)
        self.assertEqual(self.stored('remote_max_s'), 300)


del Base, TestFrameRealFacade

if __name__ == '__main__':
    unittest.main()
