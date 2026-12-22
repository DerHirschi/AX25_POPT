"""U2 (b): INP neighbours without a fixed AXIP route. TNN learns their address from received frames
(dynamic AXIP route); PoPT learns it in the MH list and the routing link uses it (resolve_axip ->
connect). Real MH (ax25Statistics.MH) fed like by a port thread, made-up calls MD..., loopback/RFC 5737
addresses, UDP ports 10093+."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tempfile
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_util import ax25MHList, ax25Statistics
from core.routing.constants import INP
from core.routing.link_manager import LinkManager
from core.routing.routing_db import Peer

AXIP_PORT = 2


class _FakeUserDB:
    def __init__(self):
        self.axip = {}

    def get_entry(self, call, add_new=True):
        return SimpleNamespace(LOC='', Distance=-1)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return self.axip.get(call, ('', 0))


def _frame(fm, axip, to='MD1NOD', ctl='SABM'):
    return dict(from_call_str=fm, to_call_str=to, via_calls_str_c_bit=[], ax25_raw=b'x' * 20, payload_len=0,
                ctl_flag=ctl, rx_time=datetime.now(), axip_add=axip, uid=f'{fm}:{to}:{time.monotonic()}')


class TestLearnedAxipRoute(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.userdb = _FakeUserDB()
        for target, name, value in ((ax25MHList, 'CFG_mh_data_file', tmp.name + '/mh.popt'),
                                    (ax25MHList, 'USER_DB', self.userdb),
                                    (ax25MHList, 'mh_limits', lambda cfg: (100, ax25MHList.MH_MAX_ROUTES_PER_CALL,
                                                                           ax25MHList.MH_MAX_TO_CALLS_PER_CALL))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch('UserDB.UserDBmain.USER_DB', self.userdb)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        self.mh._own_bases = (time.monotonic() + 3600, frozenset({'MD1NOD'}))
        self.cm = mock.MagicMock()
        self.conn = mock.MagicMock()
        self.cm.new_outgoing_connection.return_value = (self.conn, '')
        self.engine = SimpleNamespace(
            node_call='MD1NOD', post=mock.MagicMock(),
            # like PoPTCore: get_MH is a property, not a method
            popt=SimpleNamespace(get_MH=self.mh, connection_manager=self.cm),
            get_port=lambda port_id: SimpleNamespace(port_typ='AXIP' if port_id == AXIP_PORT else 'KISS'),
            db=SimpleNamespace(peers=[]))
        self.links = LinkManager(self.engine)
        self.peer = Peer(dict(call='MD4NOD', port_id=AXIP_PORT, typ=INP, enabled=True))

    def heard(self, call, axip, ctl='SABM'):
        self.mh.mh_input(_frame(call, axip, ctl=ctl), AXIP_PORT, tx=False)
        self.assertTrue(self.mh.mh_task())

    def test_not_heard_yet_no_address(self):
        self.assertEqual(self.links.resolve_axip(self.peer), ('', 0))

    def test_address_learned_from_a_received_frame_is_used_for_the_link(self):
        self.heard('MD4NOD', ('127.0.0.1', 10095))
        self.assertEqual(self.links.resolve_axip(self.peer), ('127.0.0.1', 10095))
        self.links._connect(self.peer)
        kwargs = self.cm.new_outgoing_connection.call_args.kwargs
        self.assertEqual(kwargs['axip_add'], ('127.0.0.1', 10095))
        self.assertEqual((kwargs['dest_call'], kwargs['own_call'], kwargs['port_id']), ('MD4NOD', 'MD1NOD', AXIP_PORT))
        self.conn.set_l3_link.assert_called_once_with(self.engine)

    def test_any_frame_teaches_the_address(self):
        """TNN learns from UI, UA and SABM; PoPT from every received frame (e.g. the INP L3RTT I frames)."""
        self.heard('MD4NOD', ('127.0.0.1', 10096), ctl='I')
        self.assertEqual(self.links.resolve_axip(self.peer), ('127.0.0.1', 10096))

    def test_new_address_replaces_the_old_one(self):
        self.heard('MD4NOD', ('127.0.0.1', 10095))
        self.heard('MD4NOD', ('127.0.0.1', 10097))          # neighbour with a dynamic address
        self.assertEqual(self.links.resolve_axip(self.peer), ('127.0.0.1', 10097))

    def test_only_the_neighbours_own_frames_count(self):
        self.heard('MD5NOD', ('127.0.0.1', 10095))
        self.assertEqual(self.links.resolve_axip(self.peer), ('', 0))

    def test_fixed_address_wins_over_learned(self):
        self.heard('MD4NOD', ('127.0.0.1', 10095))
        fixed = Peer(dict(call='MD4NOD', port_id=AXIP_PORT, typ=INP, enabled=True,
                          axip_ip='192.0.2.40', axip_port=10093))
        self.assertEqual(tuple(self.links.resolve_axip(fixed)), ('192.0.2.40', 10093))

    def test_user_db_address_when_not_in_mh(self):
        self.userdb.axip['MD4NOD'] = ('192.0.2.41', 10094)
        self.assertEqual(tuple(self.links.resolve_axip(self.peer)), ('192.0.2.41', 10094))

    def test_learned_address_survives_a_restart_of_the_mh(self):
        """TNN forgets learned routes on restart (they are not in the TNB); the PoPT MH list is saved."""
        self.heard('MD4NOD', ('127.0.0.1', 10095))
        self.mh.save_mh_data()
        mh2 = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))
        self.engine.popt.get_MH = mh2
        self.assertEqual(tuple(self.links.resolve_axip(self.peer)), ('127.0.0.1', 10095))

    def test_mh_found_over_every_accessor(self):
        """get_mh() method (new core), get_MH property (core) and get_MH() method (GUI root)."""
        self.heard('MD4NOD', ('127.0.0.1', 10095))
        for popt in (SimpleNamespace(get_mh=lambda: self.mh),
                     SimpleNamespace(get_MH=self.mh),
                     SimpleNamespace(get_MH=lambda: self.mh)):
            self.engine.popt = popt
            self.assertEqual(tuple(self.links.resolve_axip(self.peer)), ('127.0.0.1', 10095))


if __name__ == '__main__':
    unittest.main()
