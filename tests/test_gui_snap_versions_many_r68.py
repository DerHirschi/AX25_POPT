import cli  # noqa: F401  (test convention: import cli first)
"""R68 (DEV-GUI/berichte/WARTESTELLEN_R67.md #6, CORE>GUI-41 (B)): a client with snapshot_versions(names) answers
the versions of all snapshot names in one round trip. A stale or new name then asks for every name known to the
window and every snapshot the core registers (at most SNAP_NAMES_MAX) at once, and all of them start their age
again - before each name cost its own snapshot_version (ca. 45 round trips in a smoke run at 200 ms). A name
missing in the answer (role, local only) is asked alone; a client without snapshot_versions (or the UiClient base
raising NotImplementedError), a broken answer or a lost connection work as before. The main window's build reads
before its collector exists: its early versions serve then."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import queries
from core.ui_port.events import UiEvents
from gui.guiMain import ui_access
from gui.guiMain.ui_snap_versions import MAX_AGE_S, SnapVersions
from test_gui_snap_versions_s34a import Clock, VClient, window


class ManyClient(VClient):

    def __init__(self, bus=None, missing=(), broken=False, raises=None):
        super().__init__(bus or UiEvents())
        self.data['ports'] = {}
        self.versions['ports'] = 1
        self.many_asked = []
        self.missing, self.broken, self.raises = set(missing), broken, raises

    def snapshot_versions(self, names):
        self.many_asked.append(tuple(names))
        if self.raises is not None:
            raise self.raises
        if self.broken:
            return 'no dict'
        return {n: self.versions[n] for n in names if n in self.versions and n not in self.missing}


def read_all(win):
    for name in ('channels', 'core_state', 'ports'):
        ui_access.snapshot(win, name)


class TestOneRoundTrip(unittest.TestCase):

    def test_first_read_learns_every_registered_name(self):
        clock = Clock()
        client = ManyClient()
        win, _ = window(client, clock)
        read_all(win)                                   # one round trip learns channels, core_state and ports
        self.assertEqual(client.version_asked, [])
        self.assertEqual(len(client.many_asked), 1)
        first = client.many_asked[0]
        self.assertEqual(first[0], 'channels')          # the name asked for comes first
        self.assertLessEqual(len(first), queries.SNAP_NAMES_MAX)
        self.assertEqual(set(first), {'channels'} | set(sorted(set(queries.SNAPSHOTS) - {'channels'})
                                                          [:queries.SNAP_NAMES_MAX - 1]))
        client.many_asked.clear()
        clock.t += MAX_AGE_S                            # all stale at once: one round trip renews every name
        read_all(win)
        self.assertEqual(len(client.many_asked), 1)
        self.assertEqual(client.version_asked, [])

    def test_at_most_the_core_limit(self):
        client = ManyClient()
        win, _ = window(client)
        with mock.patch.dict(queries.SNAPSHOTS, {f'x.snap{i:03d}': None for i in range(100)}):
            ui_access.snapshot(win, 'channels')
        self.assertEqual(len(client.many_asked[0]), queries.SNAP_NAMES_MAX)

    def test_lost_event_still_caught(self):
        clock = Clock()
        client = ManyClient()
        win, _ = window(client, clock)
        self.assertEqual(ui_access.busy_channels(win), {1})
        client.change('channels', {5: {}}, publish=False)
        clock.t += MAX_AGE_S
        self.assertEqual(ui_access.busy_channels(win), {5})

    def test_event_newer_than_answer_kept(self):
        clock = Clock()
        client = ManyClient()
        win, sv = window(client, clock)
        ui_access.busy_channels(win)
        client.change('channels', {6: {}})              # event: version 2
        client.versions['channels'] = 1                 # a late answer with the old version
        clock.t += MAX_AGE_S
        self.assertEqual(ui_access.busy_channels(win), {6})


class TestAsBefore(unittest.TestCase):

    def test_missing_name_asked_alone(self):
        client = ManyClient(missing={'core_state'})
        win, _ = window(client)
        ui_access.snapshot(win, 'core_state')
        self.assertEqual(client.version_asked, ['core_state'])

    def test_broken_answer_asked_alone(self):
        client = ManyClient(broken=True)
        win, _ = window(client)
        self.assertEqual(ui_access.busy_channels(win), {1})
        self.assertEqual(client.version_asked, ['channels'])

    def test_lost_connection_no_raise(self):
        client = ManyClient(raises=ConnectionError('gone'))
        win, _ = window(client)
        with self.assertLogs('PoPT', level='WARNING'):
            ui_access.snapshot(win, 'core_state')
        self.assertEqual(client.version_asked, ['core_state'])

    def test_base_not_implemented_asked_alone_once(self):
        client = VClient()                              # snapshot_versions of the UiClient base: NotImplementedError
        win, sv = window(client)
        ui_access.snapshot(win, 'core_state')
        ui_access.snapshot(win, 'channels')
        self.assertEqual(client.version_asked, ['core_state', 'channels'])

    def test_refused_list_not_asked_again(self):
        client = ManyClient(raises=ValueError('too many'))
        win, _ = window(client)
        ui_access.snapshot(win, 'core_state')
        ui_access.snapshot(win, 'channels')
        self.assertEqual(len(client.many_asked), 1)
        self.assertEqual(client.version_asked, ['core_state', 'channels'])

    def test_client_without_many_as_before(self):
        client = VClient()
        win, _ = window(client)
        read_all_old = ('channels', 'core_state')
        for name in read_all_old:
            ui_access.snapshot(win, name)
        self.assertEqual(client.version_asked, list(read_all_old))



class TestEarlyVersions(unittest.TestCase):
    """ the main window's frames read snapshots while it is built, before its collector exists """

    def test_main_window_early_versions(self):
        client = ManyClient()
        main = SimpleNamespace(ui_client=client, snap_versions_early=SnapVersions(Clock()))
        read_all(main)
        self.assertEqual(client.version_asked, [])
        self.assertEqual(len(client.many_asked), 1)

    def test_handed_over_none_as_before(self):
        client = VClient()
        main = SimpleNamespace(ui_client=client, snap_versions_early=None)
        ui_access.snapshot(main, 'core_state')
        ui_access.snapshot(main, 'core_state')
        self.assertEqual(client.version_asked, ['core_state', 'core_state'])


if __name__ == '__main__':
    unittest.main()
