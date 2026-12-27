"""
Testwache PRIO 107 (KOORDINATION): BLIND tests of the MQTT client against doc/protokolle/mqtt.md
(feature/web-r72-mqtt @ 14308de2f), without the code. This part needs no entry point beyond the spec's own names:
- OPEN_LOCAL_ONLY (2.1, 6; DEV-Core 95dac7170): mqtt_cfg 'enabled' and 'commands' can be switched on only at
  the PoPT computer; over the network only off. Checked through net_admin.refusal for cfg.set from 'net'.
- No addresses (2.3, 6): ha_discovery.no_address - IPv4 (with a port), IPv6 and host names become '…', versions
  like 2.127.88 stay, control and bidi characters go.
Addresses RFC 5737 / 3849, calls MD<n>xxx.
"""
import cli  # noqa: F401
import copy
import importlib.util
import unittest
from types import SimpleNamespace
from unittest import mock

REC = SimpleNamespace(account='MD5ADM')


def has(mod, attr=None):
    if importlib.util.find_spec(mod) is None:
        return False
    if attr is None:
        return True
    return hasattr(importlib.import_module(mod), attr)


@unittest.skipUnless(has('core.ui_port.net_admin', 'OPEN_LOCAL_ONLY'), 'OPEN_LOCAL_ONLY not built (DEV-Core)')
class OpenLocalOnly(unittest.TestCase):
    def stored(self, **kw):
        from cfg.mqtt_cfg import getNew_mqtt_cfg
        cfg = getNew_mqtt_cfg()
        cfg.update(kw)
        return cfg

    def verdict(self, stored, change, origin='net'):
        from core.ui_port import net_admin as na
        from core.ui_port.commands import COMMANDS
        new = copy.deepcopy(stored)
        new.update(change)
        with mock.patch.object(na, '_stored', return_value=stored):
            return na.refusal(COMMANDS['cfg.set'], origin, 'admin', {'area': 'mqtt_cfg', 'value': new}, REC)

    def test_defaults_off(self):
        cfg = self.stored()
        self.assertIs(cfg.get('enabled'), False)
        self.assertIs(cfg.get('commands'), False)

    def test_on_from_the_net_refused(self):
        for key in ('enabled', 'commands'):
            with self.subTest(key=key):
                self.assertTrue(self.verdict(self.stored(), {key: True}), f'{key} switched on from the net')

    def test_off_from_the_net_allowed(self):
        for key in ('enabled', 'commands'):
            with self.subTest(key=key):
                self.assertEqual(self.verdict(self.stored(**{key: True}), {key: False}), '')

    def test_truthy_forms_count_as_on(self):
        for value in (1, 'on', 'true', [1]):
            with self.subTest(value=value):
                self.assertTrue(self.verdict(self.stored(), {'enabled': value}), repr(value))

    def test_unchanged_on_stays_allowed(self):
        """ an admin from the net may change another field while it is on (set at the core) """
        self.assertEqual(self.verdict(self.stored(enabled=True, commands=True), {'publish_interval_s': 120}), '')


@unittest.skipUnless(has('mqtt_client.ha_discovery', 'no_address'), 'ha_discovery.no_address not built')
class NoAddress(unittest.TestCase):
    def clean(self, text):
        from mqtt_client.ha_discovery import no_address
        return no_address(text)

    def test_addresses_go(self):
        for text, gone in (('Ping 198.51.100.7', '198.51.100.7'), ('to 192.0.2.10:8883', '192.0.2.10'),
                           ('v6 2001:db8::5 up', '2001:db8::5'), ('host broker.example.org', 'example.org'),
                           ('at mqtt.local', 'mqtt.local')):
            with self.subTest(text=text):
                out = self.clean(text)
                self.assertNotIn(gone, out)
                self.assertIn('…', out)

    def test_versions_and_plain_text_stay(self):
        for text in ('PoPT 2.127.88', 'Port 1', 'Tür offen', 'Temp 21.5'):
            with self.subTest(text=text):
                self.assertEqual(self.clean(text), text)

    def test_control_and_bidi_go(self):
        out = self.clean('A\x1b[2JB‮C\x07')
        self.assertFalse(any(ord(c) < 32 or c in '‮‭⁦⁧⁨⁩' for c in out), repr(out))


if __name__ == '__main__':
    unittest.main()
