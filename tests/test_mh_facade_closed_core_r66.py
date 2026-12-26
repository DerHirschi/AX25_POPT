"""R66 (GUI-2 bug hunt, closed core): the MH window's facade (gui/guiMH/mh_facade.py) called ui.subscribe()
directly; a closed client raises RuntimeError there (core/ui_port/client.py) and the MH window did not open at all.
Now subscribe_or_none: no subscription, the window opens with empty tables, closing it stays quiet."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from fake_ui_client import FakeUiClient
from gui.guiMH import mh_facade as fm


class ClosedClient(FakeUiClient):
    """ like the real client after close(): subscribe raises """
    def subscribe(self, handler, kinds=None, name=None):
        if self.closed:
            raise RuntimeError(f'{self.client_id}: closed')
        return super().subscribe(handler, kinds=kinds, name=name)


class ClosedCoreTest(unittest.TestCase):
    def test_opens_without_subscription_and_closes_quietly(self):
        ui = ClosedClient()
        ui.close()
        with self.assertLogs(level='WARNING'):              # one throttled line says why there are no events
            mh = fm.FacadeMH(ui)
        self.assertIsNone(mh._sub)
        mh.close()
        self.assertEqual(ui.subs, [])

    def test_open_client_still_subscribes(self):
        ui = ClosedClient()
        mh = fm.FacadeMH(ui)
        self.assertEqual(len(ui.subs), 1)
        mh.close()
        self.assertEqual(ui.subs, [])


if __name__ == '__main__':
    unittest.main()
