import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G3: PRP remote monitor buffer in the main GUI is bounded per UID and in the number of UIDs."""
import unittest

from gui.guiMain.remote_mon_buffer import RemoteMonBuffers, MAX_PACKS, MAX_UIDS


class TestRemoteMonBuffers(unittest.TestCase):
    def test_packets_per_uid_are_limited(self):
        b = RemoteMonBuffers(max_uids=2, max_packs=3)
        for i in range(10):
            b.append('u1', i)
        self.assertEqual(list(b.as_dict()['u1']), [7, 8, 9])

    def test_least_recently_active_uid_goes(self):
        b = RemoteMonBuffers(max_uids=2, max_packs=10)
        b.append('u1', 1)
        b.init_uid('u2')
        b.append('u1', 2)            # u1 active again
        b.append('u3', 3)            # u2 goes
        self.assertEqual(sorted(b.as_dict()), ['u1', 'u3'])
        self.assertEqual(list(b.as_dict()['u1']), [1, 2])

    def test_many_connections_stay_bounded(self):
        b = RemoteMonBuffers()
        for i in range(1000):
            b.append(f'uid{i}', {'n': i})
        self.assertEqual(len(b), MAX_UIDS)
        self.assertEqual(MAX_PACKS, 10000)

    def test_readers_get_a_plain_dict(self):
        b = RemoteMonBuffers()
        b.init_uid('u1')
        d = b.as_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(list(d['u1']), [])
        self.assertIsNone(d.get('nope'))


if __name__ == '__main__':
    unittest.main()
