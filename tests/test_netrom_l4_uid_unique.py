"""
R73 ws run, test_routing_local_link (flake): two L4 sessions of the same millisecond got the same uid - the uid was
'NR-<ms>-<id(self) & 0xFFFF>', and with 16-byte aligned objects that is ~12 bits. A local link builds uplink and
target at once; connection_manager.l4_sessions is keyed by the uid, so one session pushed the other out.
Now the last part is a running number: unique for 65536 sessions within one millisecond. Calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP


def popt():
    p = mock.MagicMock()
    p.connection_manager = SimpleNamespace(l4_sessions={}, del_link=lambda uid: None, end_connection=lambda c: None)
    p.userDB = SimpleNamespace(get_entry=lambda c, add_new=True: None)
    p.get_gui = lambda: None
    p.get_bbs = lambda: None
    return p


class TestUid(unittest.TestCase):
    def build(self, n, keep=True):
        host, kept, uids = popt(), [], []
        with mock.patch('ax25.ax25_netrom.l4_session.time.time', return_value=1798390651.772), \
                mock.patch.object(NetRomL4Session, '_init_prp', lambda s: _DummyPRP()), \
                mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock())):
            for i in range(n):
                s = NetRomL4Session(host, 'MD2BBS', f'MD1NO{chr(65 + i % 26)}', port_id=0)
                uids.append(s.uid)
                if keep:
                    kept.append(s)              # all alive at once, as uplink and target of a local link
        return uids

    def test_same_millisecond_alive_together(self):
        uids = self.build(300)
        self.assertEqual(len(set(uids)), len(uids))
        self.assertTrue(all(u.startswith('NR-1798390651772-') and len(u.rsplit('-', 1)[1]) == 4 for u in uids))

    def test_same_millisecond_freed_in_between(self):
        """ an object freed and the next one built at the same address: id() is the same, the uid is not """
        uids = self.build(50, keep=False)
        self.assertEqual(len(set(uids)), len(uids))


if __name__ == '__main__':
    unittest.main()
