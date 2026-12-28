"""
S3.4a (BAUPLAN_S3_4A_VERSIONEN_IM_STROM): ui_access.snapshot takes the versions of the core's snapshots from the
event stream (snapshot_changed) instead of one snapshot_version per read.

  * a tasker round without change asks the core nothing (no snapshot_version, no query)
  * a new version (event) reads the snapshot once; a resync reads every name once again
  * safety net: a lost event costs at most MAX_AGE_S
  * without events nothing locally gets slower: never more core calls than before S3.4a
Tk-free; calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from types import SimpleNamespace

from core.ui_port.client import UiClient
from core.ui_port.events import UiEvents
from gui.guiMain import ui_access
from gui.guiMain import ui_snap_versions
from gui.guiMain.ui_snap_versions import MAX_AGE_S, SnapVersions


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class VClient(UiClient):
    """ a client with versioned snapshots on a real event bus: change() is what the core's refresh does """
    origin = 'local'
    role = 'admin'
    client_id = 'local1'

    def __init__(self, bus=None, subscribe=True):
        self.bus = bus if bus is not None else UiEvents()
        self.data = {'channels': {1: {'to_call': 'MD2ABC'}}, 'core_state': {'dx_alarm': False}}
        self.versions = {name: 1 for name in self.data}
        self.queried, self.version_asked = [], []
        self.subs = []
        if not subscribe:
            self.subscribe = None

    def query(self, name, /, **args):
        self.queried.append(name)
        return self.data[name]

    def snapshot_version(self, name):
        self.version_asked.append(name)
        return self.versions.get(name, 0)

    def subscribe(self, handler, kinds=None, name=None):
        sub = self.bus.subscribe(handler, name=name, kinds=kinds)
        self.subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        self.bus.unsubscribe(sub)
        self.subs.remove(sub)

    def close(self):
        pass

    def change(self, name, value, publish=True):
        self.data[name] = value
        self.versions[name] += 1
        if publish:
            self.bus.publish('snapshot_changed', name=name, version=self.versions[name])


def window(client, clock=None):
    col = SimpleNamespace(snap_versions=SnapVersions(clock or Clock()))
    return SimpleNamespace(ui_client=client, ui_collector=col), col.snap_versions


class TestFromTheStream(unittest.TestCase):

    def test_rounds_without_change_ask_nothing(self):
        client = VClient()
        win, _ = window(client)
        for _ in range(10):
            self.assertEqual(ui_access.busy_channels(win), {1})
        self.assertEqual(client.version_asked, ['channels'])         # once, the first read
        self.assertEqual(client.queried, ['channels'])

    def test_new_version_reads_once(self):
        client = VClient()
        win, _ = window(client)
        ui_access.busy_channels(win)
        client.change('channels', {2: {}, 3: {}})
        for _ in range(5):
            self.assertEqual(ui_access.busy_channels(win), {2, 3})
        self.assertEqual(client.queried, ['channels', 'channels'])
        self.assertEqual(client.version_asked, ['channels'])

    def test_names_apart(self):
        client = VClient()
        win, _ = window(client)
        ui_access.busy_channels(win)
        ui_access.snapshot(win, 'core_state')
        client.change('core_state', {'dx_alarm': True})
        self.assertEqual(ui_access.busy_channels(win), {1})
        self.assertTrue(ui_access.snapshot(win, 'core_state')['dx_alarm'])
        self.assertEqual(client.queried, ['channels', 'core_state', 'core_state'])

    def test_resync_reads_every_name_once_again(self):
        client = VClient()
        win, versions = window(client)
        ui_access.busy_channels(win)
        ui_access.snapshot(win, 'core_state')
        client.change('channels', {5: {}}, publish=False)          # its event was lost ...
        versions._handle('resync', {'dropped': 3})                  # ... the bus says so
        for _ in range(3):
            self.assertEqual(ui_access.busy_channels(win), {5})
            ui_access.snapshot(win, 'core_state')
        self.assertEqual(client.version_asked, ['channels', 'core_state', 'channels', 'core_state'])
        self.assertEqual(client.queried, ['channels', 'core_state', 'channels'])
        self.assertEqual(versions.resyncs, 1)

    def test_old_or_merged_event_reads_no_older_value(self):
        client = VClient()
        win, versions = window(client)
        ui_access.busy_channels(win)
        client.change('channels', {2: {}}, publish=False)
        client.change('channels', {3: {}}, publish=False)
        versions._handle('snapshot_changed', {'name': 'channels', 'version': 2})   # merged: an older version
        self.assertEqual(ui_access.busy_channels(win), {3})                         # read: the value is current

    def test_event_before_the_answer_is_kept(self):
        """ the answer to snapshot_version is older than an event already taken: the newer version stays """
        clock = Clock()
        client = VClient()
        win, versions = window(client, clock)
        ui_access.busy_channels(win)
        clock.t += MAX_AGE_S
        versions._handle('snapshot_changed', {'name': 'channels', 'version': 7})
        self.assertEqual(versions.version(client, 'channels', lambda name: 2), 7)


class TestSafetyNet(unittest.TestCase):

    def test_lost_event_read_again_after_max_age(self):
        clock = Clock()
        client = VClient()
        win, _ = window(client, clock)
        self.assertEqual(ui_access.busy_channels(win), {1})
        client.change('channels', {4: {}}, publish=False)          # the event never comes
        clock.t += MAX_AGE_S - 0.1
        self.assertEqual(ui_access.busy_channels(win), {1})         # not yet: the old value
        clock.t += 0.1
        self.assertEqual(ui_access.busy_channels(win), {4})         # at most MAX_AGE_S later
        self.assertEqual(client.version_asked, ['channels', 'channels'])

    def test_max_age_safety_net_only(self):
        """ PRIO 98 (CORE>GUI-41): the stream is reliable (drop -> resync, merged per name), the net only catches a
        lost event - every 5 s it cost one round trip per name (200 ms smoke: ~7.5 s per name); at most 30 s """
        self.assertGreaterEqual(ui_snap_versions.MAX_AGE_S, 20.0)
        self.assertLessEqual(ui_snap_versions.MAX_AGE_S, 30.0)

    def test_an_event_restarts_the_age(self):
        clock = Clock()
        client = VClient()
        win, _ = window(client, clock)
        ui_access.busy_channels(win)
        clock.t += MAX_AGE_S - 1
        client.change('channels', {2: {}})
        clock.t += MAX_AGE_S - 1
        self.assertEqual(ui_access.busy_channels(win), {2})
        self.assertEqual(client.version_asked, ['channels'])


class TestNotSlowerWithoutEvents(unittest.TestCase):
    """ without events (none published, no subscription, no collector) the window asks the core never more often
    than before S3.4a: one snapshot_version per read at most, a query only on a new version """

    def rounds(self, win, client, clock, n=20, step=1.0):
        for _ in range(n):
            ui_access.busy_channels(win)
            clock.t += step
        return len(client.version_asked), len(client.queried)

    def test_no_events_published(self):
        clock = Clock()
        client = VClient()
        win, _ = window(client, clock)
        asked, queried = self.rounds(win, client, clock)
        self.assertLessEqual(asked, 20 // int(MAX_AGE_S) + 1)       # before: 20
        self.assertEqual(queried, 1)

    def test_client_without_subscription_as_before(self):
        clock = Clock()
        client = VClient(subscribe=False)
        win, _ = window(client, clock)
        asked, queried = self.rounds(win, client, clock)
        self.assertEqual((asked, queried), (20, 1))                 # exactly the old behaviour

    def test_without_collector_as_before(self):
        clock = Clock()
        client = VClient()
        win = SimpleNamespace(ui_client=client)
        asked, queried = self.rounds(win, client, clock)
        self.assertEqual((asked, queried), (20, 1))
        self.assertEqual(client.subs, [])

    def test_stand_in_collector_as_before(self):
        """ a window whose root is a MagicMock (many window tests): its 'collector' is no SnapVersions """
        from unittest import mock
        clock = Clock()
        client = VClient()
        win = SimpleNamespace(ui_client=client, ui_collector=mock.MagicMock())
        asked, queried = self.rounds(win, client, clock)
        self.assertEqual((asked, queried), (20, 1))
        self.assertEqual(ui_access.snapshot_version(win, 'channels'), 1)

    def test_subscription_failing_as_before(self):
        clock = Clock()
        client = VClient()

        def refuse(*_a, **_k):
            raise RuntimeError('the core has no UI event bus')
        client.subscribe = refuse
        win, _ = window(client, clock)
        with self.assertLogs('PoPT', 'WARNING'):
            asked, queried = self.rounds(win, client, clock)
        self.assertEqual((asked, queried), (20, 1))

    def test_one_subscription_per_client(self):
        client, other = VClient(), VClient()
        win, versions = window(client)
        for _ in range(5):
            ui_access.busy_channels(win)
        self.assertEqual(len(client.subs), 1)
        win.ui_client = other
        ui_access.busy_channels(win)
        self.assertEqual((len(client.subs), len(other.subs)), (0, 1))     # the old one is given back
        versions.detach()
        self.assertEqual(other.subs, [])


class TestSnapshotVersion(unittest.TestCase):

    def test_public_version_reader(self):
        client = VClient()
        win, _ = window(client)
        self.assertEqual(ui_access.snapshot_version(win, 'channels'), 1)
        client.change('channels', {})
        self.assertEqual(ui_access.snapshot_version(win, 'channels'), 2)
        self.assertEqual(client.version_asked, ['channels'])
        self.assertEqual(ui_access.snapshot_version(SimpleNamespace(), 'channels'), 0)

    def test_gui_asks_versions_only_in_ui_access(self):
        """ ratchet: no window asks client.snapshot_version itself (S3.4a: the version comes from the stream) """
        import os
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        found = []
        allowed = {os.path.join('gui', 'guiMain', 'ui_access.py'),
                   os.path.join('gui', 'guiMain', 'ui_snap_versions.py')}
        for top, _dirs, files in os.walk(os.path.join(root, 'gui')):
            for fn in files:
                if not fn.endswith('.py'):
                    continue
                path = os.path.join(top, fn)
                rel = os.path.relpath(path, root)
                if rel in allowed:
                    continue
                with open(path, encoding='utf-8') as fh:
                    # R76: ui_access.snapshot_version( is the way (a window asking its own client is not)
                    if re.search(r"snapshot_version['\"]|(?<!ui_access)\.snapshot_version\(", fh.read()):
                        found.append(rel)
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
