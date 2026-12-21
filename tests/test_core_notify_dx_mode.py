"""Notify category dx_mode: core/dx_mode.py publishes 'dx_mode'; before it was no category, so never sent."""
import unittest

from cfg.notify_cfg import CATEGORIES, getNew_notify_cfg
from cfg.schema.notify import CATEGORY_TEXTS
from core.dx_mode import DxMode
from core.notify import texts
import core.notify as notify
from test_core_notify import _HubCase, _cfg, setUpModule, tearDownModule  # noqa: F401  (host key)

ON = 'DX mode on: port(s) 1, by hand, ends at 12:00 at the latest'


class TestCategory(unittest.TestCase):
    def test_off_by_default_with_texts(self):
        self.assertIs(CATEGORIES['dx_mode'], False)
        self.assertIs(getNew_notify_cfg()['categories']['dx_mode'], False)
        self.assertIn('dx_mode', CATEGORY_TEXTS)
        for lang in ('DE', 'EN'):
            self.assertIn('dx_mode', texts.TEXTS[lang])


class TestDxModeMessage(_HubCase):
    def tearDown(self):
        notify.uninstall()

    def _run(self, on: bool):
        cfg = _cfg()
        cfg['categories']['dx_mode'] = on
        hub = self.make(cfg)
        notify.install(hub)
        DxMode._notify(ON)              # the call core/dx_mode.py makes on start() / stop()
        hub.process()
        return self.texts()

    def test_arrives_when_on(self):
        self.assertEqual(self._run(True), [ON])

    def test_nothing_when_off(self):
        self.assertEqual(self._run(False), [])


if __name__ == '__main__':
    unittest.main()
