"""
PRIO 176 LOCAL_ONLY per role (KOORDINATION>TESTWACHE-134/135): the remote GUI as admin, every query once (way
'then'), checked against the rights table - see tests/gui_compare/roles.py. Needs a display (suite.sh), ~2 min.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gui_compare.roles import RoleCase  # noqa: E402


class TestRoleAdmin(RoleCase, unittest.TestCase):
    ROLE = 'admin'
    KNOWN = {     # PRIO 176 findings 29.12. (KOORDINATION>TESTWACHE-134/135): each is open until fixed or MASKED
        'bbs.import_state': 'local_only, not offered to this role over the network',
        # SECURITY>CORE-160, DEV-Core d74030998
        'pipe.cfgs': 'REMOTE_SYSTEM, masked command lines still open',
        'prp.gpio_client': 'local_only, not offered to this role over the network',
        'prp.shell_client': 'local_only, not offered to this role over the network',
        'prp.shell_state': 'local_only, not offered to this role over the network',
        'userdb.access': 'secret: only with reveal (secret_read) - Security reading',
    }


if __name__ == '__main__':
    unittest.main()
