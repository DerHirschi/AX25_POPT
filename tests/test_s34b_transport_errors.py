"""
S3.4b point 6 (GUI-2>KOORDINATION-162 find 3): a client that raises on every call (ConnectionError of a network
client whose connection is gone) never reaches a window - every way of the GUI to the core treats it like "no
client": None / 0 / no connection, logged throttled.

The whole GUI against such a client: the smoke test with POPT_FUNK_LATENCY_MS=0 POPT_FUNK_LATENCY_RAISE=1 (latency
probe, raise mode) runs to GUI_EXIT_OK without a traceback of the GUI. Here the single ways, and a ratchet on the
direct client calls outside ui_access (S3.4c moves them into the area helpers).
"""
import cli  # noqa: F401  (test convention: import cli first)
import os
import re
import unittest
from types import SimpleNamespace

from core.ui_port.client import UiClient
from gui.guiMain import ui_access
from gui.guiMain.ui_snap_versions import SnapVersions
from log_assert import assert_no_logs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Gone(UiClient):
    """ every call raises like a network client without connection """
    origin = 'net'
    role = 'admin'
    client_id = 'net9'

    def __init__(self, exc=ConnectionError):
        self.exc = exc
        self.calls = 0

    def _boom(self, *_a, **_k):
        self.calls += 1
        raise self.exc('connection reset by peer')

    query = call = subscribe = unsubscribe = snapshot_version = _boom

    def close(self):
        pass


def window(client, with_collector=True):
    win = SimpleNamespace(ui_client=client)
    if with_collector:
        win.ui_collector = SimpleNamespace(snap_versions=SnapVersions(), result_waiters={}, slow_takt=None,
                                           results_of=lambda c: True)
    return win


class TestUiAccess(unittest.TestCase):

    def test_query_and_call(self):
        for exc in (ConnectionError, TimeoutError, BrokenPipeError, EOFError, OSError):
            with self.subTest(exc=exc.__name__):
                win = window(Gone(exc))
                name = f'zz.s34b.{exc.__name__}'
                with self.assertLogs('PoPT', 'WARNING') as logs:
                    self.assertIsNone(ui_access.core_query(win, name))
                    self.assertEqual(ui_access.core_call(win, name + '.cmd'), 0)
                self.assertTrue(all('no connection to the core' in line for line in logs.output), logs.output)

    def test_logged_throttled(self):
        win = window(Gone())
        with self.assertLogs('PoPT', 'WARNING'):
            ui_access.core_query(win, 'zz.s34b.throttled')
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            for _ in range(5):
                self.assertIsNone(ui_access.core_query(win, 'zz.s34b.throttled'))

    def test_snapshot_and_version(self):
        for with_collector in (True, False):
            with self.subTest(collector=with_collector):
                win = window(Gone(), with_collector)
                self.assertIsNone(ui_access.snapshot(win, 'channels'))
                self.assertEqual(ui_access.snapshot_version(win, 'channels'), 0)
                self.assertEqual(ui_access.busy_channels(win), frozenset())

    def test_query_try_and_call_result(self):
        win = window(Gone())
        job, why = ui_access.core_query_try(win, 'zz.s34b.try', lambda *a: self.fail('no answer can come'))
        self.assertEqual(job, 0)
        self.assertIn('no connection to the core', why)
        self.assertEqual(ui_access.core_call_result(win, 'zz.s34b.result', lambda *a: self.fail('no')), 0)

    def test_transport_keeps_other_errors(self):
        def bug():
            raise KeyError('a real bug')
        with self.assertRaises(KeyError):
            ui_access.transport(bug, 'zz')

    def test_snap_versions_subscription(self):
        from unittest import mock
        from gui.guiMain import ui_snap_versions
        versions = SnapVersions()
        client = Gone()
        with mock.patch.object(ui_snap_versions, 'log_throttled') as log:     # throttled: an earlier test may
            self.assertFalse(versions.attach(client))                          # have used its one line
        log.assert_called_once()
        self.assertEqual(versions.version(client, 'channels', lambda name: 0), 0)
        versions.detach()


class TestCollectorAndLinks(unittest.TestCase):

    def test_collector_result_subscription(self):
        from core.ui_port.events import UiEvents
        from gui.guiMain.ui_events_tk import TkUiCollector
        from unittest import mock
        from gui.guiMain import ui_events_tk
        col = TkUiCollector(SimpleNamespace(), UiEvents(), name='test-s34b-gone')
        self.addCleanup(col.close)
        with mock.patch.object(ui_events_tk, 'log_throttled') as log:         # throttled key shared with others
            self.assertFalse(col.results_of(Gone()))
        log.assert_called_once()

    def test_settings_call_result(self):
        from gui.settings import core_link
        col = SimpleNamespace(result_waiters={}, results_of=lambda c: True)
        win = SimpleNamespace(ui_client=Gone(), ui_collector=col)
        with self.assertLogs('PoPT', 'WARNING'):
            job, why = core_link.call_result(win, 'zz.s34b.settings', lambda *a: self.fail('no'))
        self.assertEqual(job, 0)
        self.assertIn('no connection to the core', why)

    def test_security_link(self):
        from gui.security.core_link import SecurityLink

        class SubOk(Gone):
            def subscribe(self, *_a, **_k):
                return object()
        link = SecurityLink(SubOk())
        got = []
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(link._send('zz.s34b.sec', lambda *a: got.append(a), 'query', {}))
        self.assertEqual(len(link._ready), 1)
        self.assertFalse(link._ready[0][1])


# direct client calls outside ui_access, per file (S3.4b: 45 in 17 files). Each catches errors itself (the smoke
# test in raise mode); they move into the area helpers over ui_access in S3.4c - the numbers only go down
DIRECT_CALLS = {
    'gui/automation/guiDxMode.py': 5, 'gui/bbs_gui/guiBBS_fwd_start.py': 2, 'gui/dama/window.py': 1,
    'gui/guiDualPortMon.py': 3, 'gui/guiMH/mh_facade.py': 3, 'gui/guiNewConnWin.py': 5,
    'gui/guiRightLevelEditor.py': 3, 'gui/mesh/chat_model.py': 2, 'gui/plots/statistic/facade_hub.py': 2,
    'gui/portgroup/window.py': 4, 'gui/schema/sources.py': 1, 'gui/security/core_link.py': 1,
    'gui/settings/cfg_write.py': 1, 'gui/settings/guiPipeToolSettings.py': 4, 'gui/station_monitor/window.py': 4,
    'gui/tnc_term/remote.py': 3, 'gui/wizard/core_link.py': 1,
}
DIRECT = re.compile(r"(?<![\w.])(?:self\.)?(?:_?client|_ui|ui_client|_link\._client)\."
                    r"(?:query|call|subscribe|snapshot_version)\(")


class TestRatchet(unittest.TestCase):

    def test_direct_client_calls_do_not_grow(self):
        found = {}
        for top, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for fn in files:
                if not fn.endswith('.py'):
                    continue
                rel = os.path.relpath(os.path.join(top, fn), ROOT).replace(os.sep, '/')
                if rel == 'gui/guiMain/ui_access.py':
                    continue
                with open(os.path.join(top, fn), encoding='utf-8') as fh:
                    n = len(DIRECT.findall(fh.read()))
                if n:
                    found[rel] = n
        grown = {f: n for f, n in found.items() if n > DIRECT_CALLS.get(f, 0)}
        self.assertEqual(grown, {}, 'a direct client call outside ui_access: use ui_access (S3.4b point 6)')
        lower = {f: (DIRECT_CALLS[f], found.get(f, 0)) for f in DIRECT_CALLS if found.get(f, 0) < DIRECT_CALLS[f]}
        self.assertEqual(lower, {}, 'fewer direct calls: lower DIRECT_CALLS here')


if __name__ == '__main__':
    unittest.main()
