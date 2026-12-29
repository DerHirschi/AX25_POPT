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
        'ft.paths': 'local_only, not offered to this role over the network',
        'pipe.cfgs': 'local_only, not offered to this role over the network',
        'pipe.of': 'local_only, not offered to this role over the network',
        'prp.gpio_client': 'local_only, not offered to this role over the network',
        'prp.shell_client': 'local_only, not offered to this role over the network',
        'prp.shell_state': 'local_only, not offered to this role over the network',
        'userdb.access': 'secret: only with reveal (secret_read) - Security reading',
        'userdb.ftp_code_state': 'local_only, not offered to this role over the network',
    }


if __name__ == '__main__':
    unittest.main()
