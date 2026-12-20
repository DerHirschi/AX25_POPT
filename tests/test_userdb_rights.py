"""DEV-UserDB R1: rights manager (UserDB/rights_manager.py) - findings U8, U17.

All calls are invented (MD<n>xxx); no file access, the user DB is a small fake.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from UserDB.rights_manager import PRPRightsManager

LEVELS = {'guest': {'no_login': ['QUIT'], 'with_login': []},
          'basic': {'no_login': ['QUIT', 'NODES'], 'with_login': ['all']},
          'admin': {'no_login': ['all'], 'with_login': ['all']}}


class _FakeDB:
    """ get_entry like UserDB: exact key, else base call, else None. """
    def __init__(self, entries):
        self.db = entries

    def get_entry(self, call_str, add_new=True, with_ssid=False):
        call_str = str(call_str).upper()
        if call_str in self.db:
            return self.db[call_str]
        return self.db.get(call_str.split('-')[0])


def _entry(**kw):
    base = dict(rights=None, blocked=False, auth_password=None, sys_pw='')
    base.update(kw)
    return SimpleNamespace(**base)


def _manager(entries, levels=None, glb=None):
    rm = PRPRightsManager.__new__(PRPRightsManager)
    rm._prp_root = None
    rm._user_db = _FakeDB(entries)
    rm._predefined_levels = dict(LEVELS if levels is None else levels)
    rm._global_rights = dict(glb or {'default_level': 'basic', 'remote_access_allowed': True, 'block_list': []})
    return rm


class RightsLevelFallbackTest(unittest.TestCase):
    """ U17: deleting/renaming 'guest' in the editor made every rights check fail with KeyError. """

    def _cfg(self, levels):
        p = patch('UserDB.rights_manager.POPT_CFG')
        cfg = p.start()
        self.addCleanup(p.stop)
        cfg.right_level_tab = levels
        return cfg

    def test_unknown_level_falls_back_to_guest(self):
        self._cfg(LEVELS)
        rm = _manager({'MD1ABC': _entry(rights='gone')})
        self.assertFalse(rm.is_cli_right('MD1ABC', 'NODES', False))
        self.assertTrue(rm.is_cli_right('MD1ABC', 'QUIT', False))

    def test_no_guest_level_means_no_rights_not_keyerror(self):
        levels = {k: v for k, v in LEVELS.items() if k != 'guest'}
        self._cfg(levels)
        rm = _manager({'MD1ABC': _entry(rights='gone')}, levels=levels)
        self.assertFalse(rm.is_cli_right('MD1ABC', 'QUIT', True))
        self.assertEqual(rm.get_allowed_cli_commands('MD1ABC', 'NODE', True), [])
        # known levels keep working without 'guest'
        rm2 = _manager({'MD2ABC': _entry(rights='admin')}, levels=levels)
        self.assertTrue(rm2.is_cli_right('MD2ABC', 'NODES', False))

    def test_custom_rights_without_guest(self):
        levels = {k: v for k, v in LEVELS.items() if k != 'guest'}
        self._cfg(levels)
        rm = _manager({'MD1ABC': _entry(rights={'no_login': ['NODES'], 'cli_rights': 2})}, levels=levels)
        self.assertIn('NODES', rm.get_allowed_cli_commands('MD1ABC', 'NODE', False))

    def test_missing_level_warns_once(self):
        from cfg.logger_config import logger
        levels = {'basic': LEVELS['basic']}
        self._cfg(levels)
        rm = _manager({'MD1ABC': _entry(rights='gone')}, levels=levels)
        with self.assertLogs(logger, level='WARNING') as logs:
            rm.is_cli_right('MD1ABC', 'QUIT', False)
            rm.is_cli_right('MD1ABC', 'QUIT', False)
        self.assertEqual(len([r for r in logs.output if 'gone' in r]), 1)


if __name__ == '__main__':
    unittest.main()
