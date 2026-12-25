"""
snapshot_changed of a local_only snapshot reaches only local subscriptions (KOORDINATION R66, before S3.4a): a network
viewer learned that e.g. sound.state or channel_states changed, though their query is refused from the net. A
snapshot without local_only goes to every role as before; an unknown name is fail-closed (local only). Subscriptions
without a client (the Tk collector, the snapshot builder) get everything as before.
"""
import unittest

import core.ui_port  # noqa: F401  (registers the snapshots)
from core.ui_port.events import UiEvents
from core.ui_port.queries import SNAPSHOTS


class TestSnapshotChangedLocal(unittest.TestCase):
    def setUp(self):
        self.events = UiEvents()
        self.got = {}

    def sub(self, label, **kw):
        self.got[label] = []
        sub = self.events.subscribe(lambda kind, f, label=label: self.got[label].append(f.get('name')),
                                    name=label, kinds={'snapshot_changed'}, **kw)
        return sub

    def run_names(self, *names):
        subs = [self.sub('net', client='c-net', role='viewer', origin='net'),
                self.sub('net_admin', client='c-adm', role='admin', origin='net'),
                self.sub('local', client='c-loc', role='viewer', origin='local'),
                self.sub('tk')]
        for name in names:
            self.events.publish('snapshot_changed', name=name, version=1)
        for sub in subs:
            sub.drain()
        return self.got

    def test_names_used_are_registered_as_expected(self):
        self.assertTrue(SNAPSHOTS['channel_states'].local_only)
        self.assertTrue(SNAPSHOTS['sound.state'].local_only)
        self.assertFalse(SNAPSHOTS['channels'].local_only)
        self.assertFalse(SNAPSHOTS['ports'].local_only)

    def test_net_gets_no_local_only_snapshot(self):
        got = self.run_names('channel_states', 'sound.state')
        self.assertEqual(got['net'], [])
        self.assertEqual(got['net_admin'], [])

    def test_local_and_tk_still_get_it(self):
        got = self.run_names('channel_states', 'sound.state')
        self.assertEqual(got['local'], ['channel_states', 'sound.state'])
        self.assertEqual(got['tk'], ['channel_states', 'sound.state'])

    def test_snapshot_for_the_net_goes_to_all_roles(self):
        got = self.run_names('channels', 'ports')
        for label in ('net', 'net_admin', 'local', 'tk'):
            self.assertEqual(got[label], ['channels', 'ports'], label)

    def test_unknown_name_fail_closed(self):
        got = self.run_names('no.such.snapshot', None, 42)
        self.assertEqual(got['net'], [])
        self.assertEqual(got['net_admin'], [])
        self.assertEqual(got['local'], ['no.such.snapshot', None, 42])


if __name__ == '__main__':
    unittest.main()
