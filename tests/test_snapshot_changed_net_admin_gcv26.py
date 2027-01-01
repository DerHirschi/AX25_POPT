""" GCV-26 (TESTWACHE-204, KOORDINATION>CORE-GCV26 31.12.): snapshot_changed goes to every client that may READ the
snapshot - the same check as the read path (queries.may_read_snapshot, also snapshot_versions). A network admin
(N172: remote admin as local) learns of new versions of connections, channel_states and mh_recent, which the net_admin
table opens to it; a network operator / viewer of a local_only snapshot does not (R66), local unchanged.
GCV-27: a network operator may not read connections at all - the remote button shows "not released", no notice. """
import unittest
from unittest import mock

import core.ui_port  # noqa: F401  (registers the snapshots)
from core.ui_port import net_admin
from core.ui_port.events import UiEvents
from core.ui_port.queries import SNAPSHOTS, may_read_snapshot

NAMES = ('connections', 'channel_states', 'mh_recent')


class Base(unittest.TestCase):
    def setUp(self):
        for name in NAMES:
            if name not in SNAPSHOTS:
                self.skipTest(f'{name} not registered')
        self.events = UiEvents()
        self.got = {}

    def got_by(self, origin, roles=('viewer', 'operator', 'admin'), names=NAMES):
        subs = []
        for role in roles:
            self.got[role] = []
            subs.append(self.events.subscribe(lambda kind, f, r=role: self.got[r].append(f.get('name')),
                                              name=role, kinds={'snapshot_changed'}, client=f'c-{role}', role=role,
                                              origin=origin))
        for name in names:
            self.events.publish('snapshot_changed', name=name, version=7)
        for sub in subs:
            sub.drain()
        return dict(self.got)


class TestGcv26(Base):
    def test_local_only_registered(self):
        for name in NAMES:
            self.assertTrue(SNAPSHOTS[name].local_only, name)

    def test_net_admin_gets_what_it_may_read(self):
        for name in NAMES:
            self.assertTrue(may_read_snapshot(name, 'net', 'admin'), name)
        self.assertEqual(self.got_by('net', ('admin',))['admin'], list(NAMES))

    def test_net_below_admin_gets_none(self):
        got = self.got_by('net', ('viewer', 'operator'))
        self.assertEqual((got['viewer'], got['operator']), ([], []))

    def test_net_admin_without_release_gets_none(self):
        """ a name the net_admin table keeps in the core (CORE_ONLY) stays unknown to the network admin """
        with mock.patch.object(net_admin, 'CORE_ONLY', frozenset(net_admin.CORE_ONLY) | {'mh_recent'}):
            got = self.got_by('net', ('admin',))
        self.assertEqual(got['admin'], ['connections', 'channel_states'])

    def test_local_unchanged(self):
        got = self.got_by('local')
        self.assertEqual(got['admin'], list(NAMES))
        self.assertEqual(got['operator'], [n for n in NAMES if SNAPSHOTS[n].role in ('viewer', 'operator')])
        self.assertEqual(got['viewer'], [n for n in NAMES if SNAPSHOTS[n].role == 'viewer'])

    def test_snapshot_versions_same_check(self):
        """ the version list of the read path and the notice say the same for every snapshot, origin, role """
        from core.ui_port.queries import snapshot_versions
        from types import SimpleNamespace
        fake = SimpleNamespace(ui_snapshots=None)
        for origin in ('local', 'net'):
            for role in ('viewer', 'operator', 'admin'):
                names = sorted(SNAPSHOTS)
                listed = set()
                for i in range(0, len(names), 50):
                    listed |= set(snapshot_versions(fake, origin, role, names[i:i + 50]))
                self.assertEqual(listed, {n for n in names if may_read_snapshot(n, origin, role)}, (origin, role))


class TestGcv27(Base):
    def test_operator_may_not_read_connections_remotely(self):
        self.assertFalse(may_read_snapshot('connections', 'net', 'operator'))
        self.assertTrue(may_read_snapshot('connections', 'local', 'operator'))


if __name__ == '__main__':
    unittest.main()
