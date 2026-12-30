"""GUI-294 (user 29.12.: no core switch - a local PoPT with its window and remote GUIs side by side, PRIO 194 with
a second core on the same computer). Checked here:
- the windows tell apart, also in a task bar (it shows the start of a title): the remote main window starts with
  the station (call, role, server), each other window of a remote GUI with the call (test_remote_gui_bad_net_fg);
- two remote GUIs to two cores on this computer (127.0.0.1, other ports): two profiles, one file, nothing lost
  when both save; two titles that differ in front.
Calls MD<n>xxx, ports 10093+n."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tempfile
import unittest

from gui.remote_connect import connect_model as cm
from gui.remote_connect.remote_link import RemoteLink
from gui.remote_connect.session import RemoteSession
from test_gui_remote_connect_r71 import FakeBar, FakeClient, FakeWin, tr

AFU = {'host': '127.0.0.1', 'port': 10093, 'tls': True, 'call': 'MD2AFU'}
CB = {'host': '127.0.0.1', 'port': 10094, 'tls': True, 'call': 'MD3CB'}


def window(profile, role='admin'):
    win = FakeWin()
    session = RemoteSession(FakeClient(), dict(profile), {'role': role})
    RemoteLink(win, FakeBar(), tr, store=None, title='PoPT 2.0').attach(session)
    return win


class TestTitles(unittest.TestCase):
    def test_station_in_front_of_the_program_name(self):
        title = window(AFU).titles[-1]
        self.assertTrue(title.startswith('MD2AFU (admin) @ 127.0.0.1:10093'), title)
        self.assertTrue(title.endswith(' – PoPT 2.0'), title)

    def test_two_cores_on_this_computer_differ_in_front(self):
        afu, cb = window(AFU).titles[-1], window(CB, 'operator').titles[-1]
        self.assertNotEqual(afu[:12], cb[:12])
        self.assertFalse(afu.startswith('PoPT') or cb.startswith('PoPT'))


class TestTwoWindowsOneFile(unittest.TestCase):
    def test_both_profiles_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, cm.FILE_NAME)
            one, two = cm.ProfileStore(path), cm.ProfileStore(path)
            one.load()
            two.load()                          # both windows read the file before either saved
            ka, kb = one.put(AFU), two.put(CB)
            one.save()
            two.save()
            again = cm.ProfileStore(path)
            again.load()
            self.assertEqual(sorted(again.keys()), sorted([ka, kb]))
            self.assertNotEqual(ka, kb)
            for key in (ka, kb):
                self.assertNotIn('password', again.profiles[key])


if __name__ == '__main__':
    unittest.main()
