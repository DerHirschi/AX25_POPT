import cli  # noqa: F401  (import order: avoids circular imports)
"""Notify category database (L18, STATISTIK>CONFIG-18): on by default, label/help and texts exist, an
alarm with a cause key arrives when on and not when off; older configs get it switched on."""
import unittest

from cfg.notify_cfg import CATEGORIES, getNew_notify_cfg, normalize_notify_cfg
from cfg.schema.notify import CATEGORY_TEXTS
from core.notify import texts
import core.notify as notify
from test_core_notify import _HubCase, _cfg, setUpModule, tearDownModule  # noqa: F401  (host key)

TEXT = 'No database since the start: history and statistics are not stored'


class TestCategory(unittest.TestCase):
    def test_on_by_default_with_texts(self):
        self.assertIs(CATEGORIES['database'], True)
        self.assertIs(getNew_notify_cfg()['categories']['database'], True)
        self.assertIn('database', CATEGORY_TEXTS)
        for lang in ('DE', 'EN'):
            self.assertIn('database', texts.TEXTS[lang])

    def test_old_config_gets_it_on(self):
        old = getNew_notify_cfg()
        del old['categories']['database']
        self.assertIs(normalize_notify_cfg(old)['categories']['database'], True)


class TestDatabaseAlarm(_HubCase):
    def tearDown(self):
        notify.uninstall()

    def _run(self, on: bool):
        cfg = _cfg()
        cfg['categories']['database'] = on
        hub = self.make(cfg)
        notify.install(hub)
        notify.alarm('database', True, TEXT, key='db_none')      # the call of core/statistics/db_provider
        hub.process()
        return self.texts()

    def test_arrives_when_on(self):
        self.assertEqual(self._run(True), [TEXT])

    def test_nothing_when_off(self):
        self.assertEqual(self._run(False), [])


if __name__ == '__main__':
    unittest.main()
