"""O2 (DEV-Security): own call heard from a foreign way as notify categories own_call_suspect / own_call_check.

Off by default (only the Security Center lists it); the engine calls hub.on_own_call(event) through
engine.add_own_call_callback (feature/security-r3 a5cfa563), already throttled there.
"""
import unittest
from unittest import mock

from cfg.notify_cfg import CATEGORIES, getNew_notify_cfg, normalize_notify_cfg
from cfg.schema.notify import CATEGORY_TEXTS
from core.notify import texts
from core.notify.hub import OWN_CALL_EVENTS
import core.notify as notify
from test_core_notify import _HubCase, _cfg, setUpModule, tearDownModule  # noqa: F401  (host key)

SUSPECT = {'event': 'own_call_suspect', 'call': 'MD1ABC', 'port': 3, 'hop': 'MD2SAW-7',
           'path': 'p3|MD2SAW-7|host-1a2b', 'n': 4, 'level': 'strong', 'first': 1766300000.0, 'notice_id': 7}
CHECK = {'event': 'own_call_check', 'call': 'MD1ABC-9', 'port': 1, 'hop': 'direct', 'path': 'p1|direct',
         'n': 2, 'level': 'check', 'first': 1766300000.0, 'notice_id': 8}


class TestCategories(unittest.TestCase):
    def test_off_by_default(self):
        for cat in OWN_CALL_EVENTS:
            self.assertIs(CATEGORIES[cat], False)
            self.assertIs(getNew_notify_cfg()['categories'][cat], False)

    def test_old_config_gets_them_off(self):
        old = getNew_notify_cfg()
        for cat in OWN_CALL_EVENTS:
            del old['categories'][cat]
        cfg = normalize_notify_cfg(old)
        self.assertEqual([cfg['categories'][c] for c in OWN_CALL_EVENTS], [False, False])

    def test_texts_and_help(self):
        for cat in OWN_CALL_EVENTS:
            self.assertIn(cat, CATEGORY_TEXTS)
            for lang in ('DE', 'EN'):
                self.assertIn(cat, texts.TEXTS[lang])
            help_de, help_en = CATEGORY_TEXTS[cat][1]
            self.assertIn('Security Center', help_de)              # GUI>SECURITY-15: entry comes anyway
            self.assertIn('Security Center', help_en)


class TestHub(_HubCase):
    def test_off_sends_nothing(self):
        cfg = _cfg()
        for cat in OWN_CALL_EVENTS:
            cfg['categories'][cat] = False
        hub = self.make(cfg)
        hub.on_own_call(SUSPECT)
        hub.on_own_call(CHECK)
        hub.process()
        self.assertEqual(self.texts(), [])

    def test_texts_without_details(self):
        hub = self.make()
        hub.on_own_call(SUSPECT)
        hub.on_own_call(CHECK)
        hub.process()
        self.assertEqual(sorted(self.texts()), sorted([
            'Suspect: own call MD1ABC from a foreign way (port 3, 4x)',
            'Check: MD1ABC-9 (foreign SSID) on port 1']))
        self.assertNotIn('MD2SAW', '\n'.join(self.texts()))      # hop is a foreign call: details only

    def test_details(self):
        hub = self.make(_cfg(details=True))
        hub.on_own_call(SUSPECT)
        hub.process()
        out = '\n'.join(self.texts())
        self.assertIn('hop MD2SAW-7, path p3|MD2SAW-7|host-1a2b', out)

    def test_ip_in_path_is_masked(self):
        hub = self.make(_cfg(details=True))
        hub.on_own_call(dict(SUSPECT, path='p3|direct|192.0.2.10'))
        hub.process()
        self.assertNotIn('192.0.2.10', '\n'.join(self.texts()))

    def test_bad_events_ignored(self):
        hub = self.make()
        for ev in (None, 'x', {}, {'event': 'security'}, {'event': 'own_call_other', 'call': 'MD1ABC'}):
            hub.on_own_call(ev)
        hub.on_own_call(dict(SUSPECT, n=True, call='MD1ABC' * 10))
        hub.process()
        self.assertEqual(len(self.texts()), 1)
        self.assertIn('MD1ABCMD1ABC from a foreign way (port 3, 1x)', self.texts()[0])   # cut to 12, n=1

    def test_grouped_per_call_and_path(self):
        hub = self.make()
        hub.on_own_call(SUSPECT)
        hub.on_own_call(SUSPECT)
        hub.on_own_call(dict(SUSPECT, path='p1|direct'))
        hub.process()
        self.assertEqual(len(self.texts()), 2)


class TestHookup(unittest.TestCase):
    def test_callback_registered(self):
        engine = mock.Mock()
        popt_cfg = mock.Mock()
        popt_cfg.get_notify_cfg.return_value = getNew_notify_cfg()
        hub = notify.create_notify(popt_cfg, security=mock.Mock(engine=engine))
        engine.add_own_call_callback.assert_called_once_with(hub.on_own_call)

    def test_engine_without_o2(self):
        popt_cfg = mock.Mock()
        popt_cfg.get_notify_cfg.return_value = getNew_notify_cfg()
        engine = mock.Mock(spec=['add_alert_callback', 'add_action_callback'])
        self.assertIsNotNone(notify.create_notify(popt_cfg, security=mock.Mock(engine=engine)))


if __name__ == '__main__':
    unittest.main()
