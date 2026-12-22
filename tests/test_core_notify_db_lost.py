"""Notify category db_lost (L2): popt_core publishes 'db_lost' with a ready text when the database can no longer
be used (DEV-Core d88349ed, key 'sqlite'/'mysql'). On by default; grouping per key like port_down."""
import unittest

from cfg.notify_cfg import CATEGORIES, getNew_notify_cfg
from cfg.notify_category_tr import CATEGORY_TR
from cfg.schema.notify import CATEGORY_TEXTS
from core.notify import texts
import core.notify as notify
from test_core_notify import _HubCase, _cfg, setUpModule, tearDownModule  # noqa: F401  (host key)

LOST = 'Database lost: disk I/O error. PoPT keeps running without the database.'


class TestCategory(unittest.TestCase):
    def test_on_by_default_with_texts(self):
        self.assertIs(CATEGORIES['db_lost'], True)
        self.assertIs(getNew_notify_cfg()['categories']['db_lost'], True)
        self.assertIn('db_lost', CATEGORY_TEXTS)
        self.assertEqual(len(CATEGORY_TR['db_lost']), 2)
        self.assertEqual([len(x) for x in CATEGORY_TR['db_lost']], [9, 9])
        for lang in ('DE', 'EN'):
            self.assertTrue(texts.TEXTS[lang]['db_lost'])


class TestDbLostMessage(_HubCase):
    def tearDown(self):
        notify.uninstall()

    def _hub(self, on=True):
        cfg = _cfg()
        cfg['categories']['db_lost'] = on
        hub = self.make(cfg)
        notify.install(hub)
        return hub

    def test_arrives_when_on(self):
        hub = self._hub()
        # the call popt_core makes (CORE>PLAN-HEADLESS-12)
        self.assertTrue(notify.publish('db_lost', LOST, detail='disk I/O error', key='sqlite'))
        hub.process()
        self.assertEqual(self.texts(), [LOST])

    def test_nothing_when_off(self):
        hub = self._hub(False)
        notify.publish('db_lost', LOST, detail='disk I/O error', key='sqlite')
        hub.process()
        self.assertEqual(self.texts(), [])

    def test_repeats_grouped_per_backend(self):
        hub = self._hub()
        for _ in range(3):
            notify.publish('db_lost', LOST, key='sqlite')
        notify.publish('db_lost', 'MySQL gone', key='mysql')
        hub.process()
        self.assertEqual(self.texts(), [LOST, 'MySQL gone'])       # the 2 repeats wait for the window summary
        self.clock.t += hub.cfg().get('window_s', 60) + 1
        hub.process()
        self.assertEqual(len(self.texts()), 3)
        self.assertIn('2', self.texts()[2])

    def test_default_text(self):
        hub = self._hub()
        notify.publish('db_lost', '', key='mysql')
        hub.process()
        self.assertEqual(self.texts(), ['Database no longer usable'])


if __name__ == '__main__':
    unittest.main()
