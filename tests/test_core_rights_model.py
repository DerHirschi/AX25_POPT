"""DEV-Rechte R1: core/rights - identity, roles, registry, caps and the decision (PLAN_RECHTE 2, R1_SCHNITTSTELLEN).

Pure data, no config, no user DB, no files. All calls are invented (MD<n>xxx).
"""
import unittest

from cli.cli_const import CLI_DEF_CMD_BASIC, CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS, CLI_DEF_CMD_ALL, \
    CLI_DEF_CMD_SYSOP, CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST, CLI_DEF_CMD_CONV
from core.rights import make_identity, with_login, role_rank, role_min, ROLES, Right, RightsRegistry, \
    default_registry, cli_right, Cap, cap_for, UserRights, Policy, Decision
from core.rights.caps import TELNET_GUEST_DENY, DEFAULT_CAP


def ident(call='MD1ABC', path='ax25', trust='link', login=None, direction='in'):
    i = make_identity(call, path, direction, trust)
    return with_login(i, login) if login else i


LOCAL = ('MD1SYS', 'local', 'local', None, 'local')


class IdentityTest(unittest.TestCase):

    def test_normalised(self):
        i = make_identity(' md1abc-7 ', 'ax25', 'in', 'link', port_id=2)
        self.assertEqual((i.call, i.base_call, i.port_id, i.login), ('MD1ABC-7', 'MD1ABC', 2, None))

    def test_unknown_values_refused(self):
        for args in (('', 'ax25', 'in', 'link'), ('MD1ABC', 'smoke', 'in', 'link'),
                     ('MD1ABC', 'ax25', 'sideways', 'link'), ('MD1ABC', 'ax25', 'in', 'trusted')):
            with self.assertRaises(ValueError):
                make_identity(*args)
        with self.assertRaises(ValueError):
            with_login(ident(), 'magic')
        with self.assertRaises(ValueError):
            with_login(ident(), None)

    def test_login_gives_a_new_identity_and_keeps_the_trust(self):
        guest = ident(path='telnet', trust='claimed')
        after = with_login(guest, 'sys')
        self.assertIsNone(guest.login)
        self.assertEqual((after.login, after.trust), ('sys', 'claimed'))
        with self.assertRaises(AttributeError):
            guest.call = 'MD2ABC'


class RolesTest(unittest.TestCase):

    def test_order(self):
        self.assertEqual(ROLES, ('restricted', 'guest', 'user', 'viewer', 'operator', 'admin'))
        self.assertLess(role_rank('restricted'), role_rank('admin'))
        self.assertEqual(role_rank('superuser'), -1)
        self.assertEqual(role_rank(''), -1)
        self.assertEqual(role_min('admin', 'user', 'operator'), 'user')
        self.assertEqual(role_min('', 'user'), '')


class RegistryTest(unittest.TestCase):

    def test_unknown_right_needs_admin(self):
        reg = RightsRegistry()
        self.assertEqual(reg.get('cli.FUTURE').min_role, 'admin')
        self.assertFalse(reg.known('cli.FUTURE'))

    def test_register_checks(self):
        reg = RightsRegistry([Right('x.a', 'x', 'user')])
        with self.assertRaises(ValueError):
            reg.register(Right('x.a', 'x', 'guest'))
        with self.assertRaises(ValueError):
            reg.register(Right('x.b', 'x', 'god'))
        with self.assertRaises(TypeError):
            reg.register(('x.c', 'x', 'user'))

    def test_every_cli_command_is_registered(self):
        reg = default_registry()
        for cmds in (CLI_DEF_CMD_SYSOP, CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST, CLI_DEF_CMD_CONV):
            for cmd in cmds:
                self.assertTrue(reg.known(cli_right(cmd)), cmd)

    def test_min_roles_from_the_default_lists(self):
        reg = default_registry()
        for cmd in CLI_DEF_CMD_BASIC:
            self.assertEqual(reg.get(cli_right(cmd)).min_role, 'restricted', cmd)
        for cmd in set(CLI_GUEST_CMDS) - set(CLI_DEF_CMD_BASIC):
            self.assertEqual(reg.get(cli_right(cmd)).min_role, 'guest', cmd)
        for cmd in set(CLI_DEF_CMD_ALL) - set(CLI_GUEST_CMDS):
            self.assertEqual(reg.get(cli_right(cmd)).min_role, 'user', cmd)
        sec = reg.get(cli_right('SEC'))
        self.assertEqual((sec.min_role, sec.needs_login), ('user', True))

    def test_tags_give_exactly_the_telnet_guest_list(self):
        reg = default_registry()
        blocked = {cmd for cmd in CLI_GUEST_CMDS if TELNET_GUEST_DENY.intersection(reg.get(cli_right(cmd)).tags)}
        self.assertEqual(set(CLI_GUEST_CMDS) - blocked, set(CLI_TELNET_GUEST_CMDS))
        for cmd in ('CONNECT', 'C!', 'AXIP', 'SETAXIP'):
            self.assertIn('air', reg.get(cli_right(cmd)).tags)


class CapsTest(unittest.TestCase):

    def test_radio(self):
        self.assertEqual(cap_for(ident()), Cap('user'))
        self.assertEqual(cap_for(ident(login='sys')), Cap('admin', login=True))
        self.assertEqual(cap_for(ident(path='netrom_l4', trust='claimed', login='prp')), Cap('admin', login=True))

    def test_telnet(self):
        guest = cap_for(ident(path='telnet', trust='claimed', login='sys'))
        self.assertEqual((guest.max_role, guest.fixed_role, guest.login), ('guest', 'guest', False))
        self.assertEqual(cap_for(ident(path='telnet', trust='verified', login='telnet_pw')), Cap('user'))
        self.assertEqual(cap_for(ident(path='telnet', trust='verified', login='sys')), Cap('admin', login=True))

    def test_unknown_path_is_fail_closed(self):
        self.assertEqual(cap_for(ident(path='mesh', trust='claimed')), DEFAULT_CAP)

    def test_outgoing_connection_is_at_most_guest(self):
        cap = cap_for(ident(login='sys', direction='out'))
        self.assertEqual((cap.max_role, cap.login), ('guest', False))

    def test_own_table(self):
        caps = {('ax25', '*', None): Cap('operator')}
        self.assertEqual(cap_for(ident(), caps), Cap('operator'))
        self.assertEqual(cap_for(ident(login='sys'), caps), DEFAULT_CAP)


class PolicyTest(unittest.TestCase):

    def setUp(self):
        self.users = {}
        self.audit = []
        self.policy = Policy(default_registry(), lookup=lambda i: self.users.get(i.call),
                             audit=lambda i, right, d: self.audit.append((i.call, right, d.reason)))

    def check(self, right, **kw):
        return self.policy.check(ident(**kw), right)

    def test_unknown_station_is_guest(self):
        cmds = self.policy.allowed_cli(ident('MD9NEW'), CLI_DEF_CMD_NODE)
        self.assertEqual(set(cmds), set(CLI_GUEST_CMDS) & set(CLI_DEF_CMD_NODE))
        self.assertEqual(self.policy.allowed_cli(ident('MD9NEW', login='sys'), CLI_DEF_CMD_NODE), cmds)

    def test_telnet_guest_whatever_the_call(self):
        self.users['MD1ADM'] = UserRights('admin', grant=frozenset([cli_right('CONNECT')]))
        for login in (None, 'sys'):
            cmds = self.policy.allowed_cli(ident('MD1ADM', 'telnet', 'claimed', login), CLI_DEF_CMD_NODE)
            self.assertEqual(set(cmds), set(CLI_TELNET_GUEST_CMDS) & set(CLI_DEF_CMD_NODE))

    def test_admin_only_after_login(self):
        self.users['MD1ADM'] = UserRights('admin')
        self.assertEqual(self.policy.effective_role(ident('MD1ADM')), 'user')
        self.assertFalse(self.check('routing.sysop', call='MD1ADM').ok)
        self.assertTrue(self.check('routing.sysop', call='MD1ADM', login='sys').ok)
        self.assertTrue(self.check('prp.admin', call='MD1ADM', path='prp', login='prp').ok)
        self.assertFalse(self.check('prp.admin', call='MD1ADM', path='telnet', trust='verified', login='telnet_pw').ok)

    def test_operator_after_login_everything_but_prp_admin(self):
        self.users['MD1OPS'] = UserRights('operator')
        self.assertTrue(self.check('routing.sysop', call='MD1OPS', login='sys').ok)
        self.assertTrue(self.check('cli.SEC', call='MD1OPS', login='sys').ok)
        self.assertFalse(self.check('prp.admin', call='MD1OPS', path='prp', login='prp').ok)
        self.assertFalse(self.check('prp.mon_cli', call='MD1OPS').ok)         # decision C: capped to user

    def test_order_of_the_rules(self):
        everything = frozenset(default_registry().names())
        self.users['MD1BLK'] = UserRights('admin', grant=everything, blocked=True)
        self.assertEqual(self.check('cli.QUIT', call='MD1BLK', login='sys'), Decision(False, 'blocked', 'admin'))
        self.users['MD1DEN'] = UserRights('admin', grant=everything, deny=frozenset(['cli.MH']))
        self.assertEqual(self.check('cli.MH', call='MD1DEN', login='sys').reason, 'deny')
        self.users['MD1TEL'] = UserRights('admin', grant=everything)
        self.assertEqual(self.check('cli.CONNECT', call='MD1TEL', path='telnet', trust='claimed').reason, 'cap_tag')
        self.assertEqual(self.check('routing.sysop', call='MD1TEL').reason, 'cap_role')   # grant lifts no cap
        self.assertEqual(self.check('system.run_cmd', call='MD1TEL', login='sys').reason, 'local_only')

    def test_explicit_only(self):
        self.users['MD1ADM'] = UserRights('admin')
        self.assertEqual(self.check('gpio.set', call='MD1ADM', login='sys').reason, 'explicit_only')
        self.users['MD1GPI'] = UserRights('user', login_grant=frozenset(['gpio.set']))
        self.assertTrue(self.check('gpio.set', call='MD1GPI', login='sys').ok)
        self.assertEqual(self.check('gpio.set', call='MD1GPI').reason, 'explicit_only')   # grant only with login

    def test_local(self):
        local = make_identity('MD1SYS', 'local', 'local', 'local')
        for right in ('prp.admin', 'routing.sysop', 'system.run_cmd', 'cli.SEC'):
            self.assertTrue(self.policy.has_right(local, right), right)
        self.assertFalse(self.policy.has_right(local, 'gpio.set'))

    def test_unknown_right_refused_for_everybody(self):
        local = make_identity('MD1SYS', 'local', 'local', 'local')
        self.assertFalse(self.policy.has_right(local, 'cli.FUTURE'))
        self.users['MD1GNT'] = UserRights('admin', grant=frozenset(['cli.FUTURE']))
        self.assertTrue(self.check('cli.FUTURE', call='MD1GNT', login='sys').ok)      # an explicit grant works

    def test_audit_only_for_refusals_of_has_right(self):
        self.assertTrue(self.policy.has_right(ident('MD9NEW'), 'cli.MH'))
        self.assertFalse(self.policy.has_right(ident('MD9NEW'), 'cli.C!'))
        self.policy.allowed(ident('MD9NEW'), ['cli.C!', 'cli.AXIP'])
        self.assertEqual(self.audit, [('MD9NEW', 'cli.C!', 'role')])

    def test_broken_lookup_or_audit_fail_closed(self):
        def broken(_identity):
            raise RuntimeError('db gone')
        policy = Policy(default_registry(), lookup=broken, audit=broken)
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(policy.has_right(ident(), 'cli.QUIT'))

    def test_restricted_and_no_role(self):
        self.users['MD1MIN'] = UserRights('restricted')
        self.assertEqual(set(self.policy.allowed_cli(ident('MD1MIN'), CLI_DEF_CMD_NODE)),
                         set(CLI_DEF_CMD_BASIC) & set(CLI_DEF_CMD_NODE))
        self.users['MD1OWN'] = UserRights('', grant=frozenset(['cli.MH']))
        self.assertEqual(self.policy.allowed_cli(ident('MD1OWN'), CLI_DEF_CMD_NODE), ['MH'])


if __name__ == '__main__':
    unittest.main()
