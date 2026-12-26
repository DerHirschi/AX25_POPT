"""
Testwache R69 (KOORDINATION>TESTWACHE-86: core_only 88c95e743 + fb6bf73d9), independent ratchets over the whole
registry: the protection of core/ui_port/net_admin.py works only if its names reach refusal() as local_only
entries that exist - refusal() returns '' at once for a name open to the net. And every config area with
LOCAL_FIELDS (a program, file, device or endpoint of this computer) must be FILE_AREAS or NET_AREAS, else a field
of it goes from the net without the switch. Plus refusal() for a network admin with the switch off / on / unreadable.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS
from core.ui_port.queries import QUERIES


def setUpModule():
    from core.ui_port import areas
    areas.load()                        # every facade, as the core at its start


def entry(name):
    return COMMANDS.get(name) or QUERIES.get(name)


class TestRatchets(unittest.TestCase):
    def test_protected_names_exist_and_are_local_only(self):
        bad = []
        for name in sorted(na.CORE_ONLY | na.REMOTE_SYSTEM | set(na.ARG_RULES)):
            e = entry(name)
            if e is None:
                bad.append((name, 'not registered'))
            elif not getattr(e, 'local_only', True):
                bad.append((name, 'open to the net: refusal() never looks at it'))
        self.assertEqual(bad, [])

    def test_every_local_fields_area_is_classified(self):
        from cfg.schema import LOCAL_FIELDS
        missing = sorted(a for a in LOCAL_FIELDS if a not in na.FILE_AREAS | na.NET_AREAS | {'web'})
        self.assertEqual(missing, [], 'areas with fields of this computer neither FILE_AREAS nor NET_AREAS')

    def test_safe_remote_names_exist(self):
        self.assertEqual(sorted(n for n in na.SAFE_REMOTE if entry(n) is None), [])


SECRETISH = __import__('re').compile(r'(pw|pass|secret|code|pin|auth|otp|cred|priv|sync_?key)', __import__('re').I)
MARK = 'TwSecret9Q'


class TestAuditKeepsNoSecret(unittest.TestCase):
    def test_every_command_secretish_argument_hidden(self):
        """ the net audit of a command keeps no plain value of an argument whose name looks like a secret (any
        nesting the arguments allow at the top level) """
        from core.ui_port import commands
        leaked = []
        for name in sorted(COMMANDS):
            spec = getattr(COMMANDS[name], 'args', None) or {}
            args = {a: MARK for a in spec if SECRETISH.search(a)}
            if not args:
                continue
            args.update({a: 'x' for a in spec if a not in args})
            out = repr(commands._audit_args(name, args))
            if MARK in out:
                leaked.append((name, sorted(a for a in args if args[a] == MARK)))
        self.assertEqual(leaked, [])

    def test_known_secrets_hidden(self):
        from core.ui_port import commands
        for name, arg in (('udbsync.key_set', 'key'), ('bbs.fwdneg_start', 'code')):
            with self.subTest(name=name):
                self.assertNotIn(MARK, repr(commands._audit_args(name, {arg: MARK})))

    def test_own_password_set_no_arguments(self):
        from core.ui_port import commands
        self.assertEqual(commands._audit_args('gui.own_password_set',
                                              {'old_password': MARK, 'new_password': MARK}), {})


class TestRefusal(unittest.TestCase):
    def refuse(self, name, role='admin', args=None, switch=False):
        with mock.patch.object(na, 'remote_system_on', return_value=switch):
            return na.refusal(entry(name), 'net', role, args, SimpleNamespace(account='MD5ADM'))

    def test_remote_system_needs_the_switch(self):
        for name in sorted(na.REMOTE_SYSTEM):
            if entry(name) is None:
                continue
            with self.subTest(name=name):
                self.assertEqual(self.refuse(name, args={}), na.REMOTE_SYSTEM_TEXT)
                self.assertNotEqual(self.refuse(name, role='operator', args={}, switch=True), '')

    def test_core_only_whatever_the_switch(self):
        for name in sorted(na.CORE_ONLY):
            with self.subTest(name=name):
                self.assertEqual(self.refuse(name, args={}, switch=True), na.CORE_ONLY_TEXT)

    def test_switch_read_error_is_off(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', side_effect=OSError('disk')):
            self.assertFalse(na.remote_system_on())
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', return_value={'gui': {'remote_system': 'yes'}}):
            self.assertFalse(na.remote_system_on(), 'only True switches it on')

    def test_prp_system_sub_ops(self):
        for op in ('RUN_COMMAND', 'REBOOT', 'SHUTDOWN', 'FILE_DOWNLOAD', 'FILE_CHUNK_REQ'):   # fixed, not the table
            with self.subTest(op=op):
                self.assertEqual(self.refuse('prp.admin_request', args={'sub_op': op}), na.REMOTE_SYSTEM_TEXT)



if __name__ == '__main__':
    unittest.main()
