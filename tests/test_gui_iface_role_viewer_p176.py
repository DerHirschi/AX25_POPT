"""
PRIO 176 LOCAL_ONLY per role (KOORDINATION>TESTWACHE-134/135): the remote GUI as viewer, every query once (way
'then'), checked against the rights table - see tests/gui_compare/roles.py. Needs a display (suite.sh), ~2 min.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gui_compare.roles import RoleCase  # noqa: E402


class _TestRoleViewer(RoleCase):
    ROLE = 'viewer'
    KNOWN = {     # PRIO 176 findings 29.12. (KOORDINATION>TESTWACHE-134/135): each is open until fixed or MASKED
        'aprs.node_position': 'local_only, not offered to this role over the network',
        'aprs.state': 'local_only, not offered to this role over the network',
        'channel_states': 'local_only, not offered to this role over the network',
        'core_state': 'local_only, not offered to this role over the network',
        'meshchat.chunk_info': 'local_only, not offered to this role over the network',
        'meshchat.dest_calls': 'local_only, not offered to this role over the network',
        'meshchat.ports': 'local_only, not offered to this role over the network',
        'meshchat.since': 'local_only, not offered to this role over the network',
        'mh_bandwidth': 'local_only, not offered to this role over the network',
        'mh_recent': 'local_only, not offered to this role over the network',
        'monitor': 'local_only, not offered to this role over the network',
        'net.live_edges': 'local_only, not offered to this role over the network',
        'net.version': 'local_only, not offered to this role over the network',
        'netinv.running': 'local_only, not offered to this role over the network',
        'port_calls': 'local_only, not offered to this role over the network',
        'port_groups': 'local_only, not offered to this role over the network',
        'stats.providers': 'local_only, not offered to this role over the network',
        'userdb.state': 'local_only, not offered to this role over the network',
    }


# suite_split rule (blocks <= 5 min): the whole catalog took ~430 s on ws (TESTWACHE-200) - two blocks
class TestRoleViewerPart1(_TestRoleViewer, unittest.TestCase):
    PART = '1-2'


class TestRoleViewerPart2(_TestRoleViewer, unittest.TestCase):
    PART = '2-2'


if __name__ == '__main__':
    unittest.main()
