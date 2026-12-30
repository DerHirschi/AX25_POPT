"""
Testwache R71 (KOORDINATION, proposal of Security): guard test. Every section of cfg/schema LOCAL_ONLY_SECTIONS
must have a rule in core/ui_port/net_admin (FILE_AREAS, NET_AREAS, DEVICE_RULES, RIGHTS_AREAS, CORE_ONLY_AREAS, the PRP area, the
web area rule) or stand in the explicit list N172_FREE below; else red. A new local-only section without a
decision on what the net may do there turns this test red.
Expected red until DEV-Core: security, automation_rules_cfg, db_cfg, notify. global_rights: DEV-Rechte.
"""
import cli  # noqa: F401
import unittest

# N172: deliberately free from the net for R71 (KOORDINATION 27.12.)
N172_FREE = frozenset({'routing', 'stat_cfgs', 'dx_mode_cfg', 'stat_compaction', 'stat_audit_export',
                       'db_maint_cfg',
                       'sd_mode_cfg'})  # P164 (KOORDINATION>CORE-248): write intervals of this disk, like db_maint_cfg
# not a cfg area: only the name of a read property for glb_rights; cfg.set on it ends as an unknown area
# (DEV-Rechte via KOORDINATION 27.12.) - proved by NotAnArea below
NOT_AN_AREA = frozenset({'global_rights'})


def covered():
    from core.ui_port import net_admin as na
    out = set(N172_FREE) | NOT_AN_AREA
    for name in ('FILE_AREAS', 'NET_AREAS', 'RIGHTS_AREAS'):
        out |= set(getattr(na, name, ()))
    out |= set(getattr(na, 'DEVICE_RULES', {}))
    out |= set(getattr(na, 'CORE_ONLY_AREAS', ()))     # areas the net never writes (security, 99d92133e)
    for name in ('PRP_AREA', 'PRP_RUN_CMD_AREA'):
        if getattr(na, name, None):
            out.add(getattr(na, name))
    out.add('web')          # net_admin.area_rule('web', ...) and the remote GUI listener rule
    return out


def missing(sections):
    have = covered()
    return sorted(s for s in sections if s not in have)


class LocalOnlyGuard(unittest.TestCase):
    def test_every_local_only_section_has_a_net_rule(self):
        from cfg.schema import LOCAL_ONLY_SECTIONS
        self.assertEqual(missing(LOCAL_ONLY_SECTIONS), [],
                         'local-only sections without a rule in net_admin and not in N172_FREE')

    def test_guard_catches_a_new_section(self):
        """ counter-check: a new fake section is red """
        self.assertEqual(missing({'tw_fake_new_cfg'}), ['tw_fake_new_cfg'])

    def test_free_list_is_local_only(self):
        """ a stale entry in N172_FREE would hide nothing but should go """
        from cfg.schema import LOCAL_ONLY_SECTIONS
        self.assertEqual(sorted((N172_FREE | NOT_AN_AREA) - set(LOCAL_ONLY_SECTIONS)), [])


class NotAnArea(unittest.TestCase):
    def test_cfg_set_global_rights_from_the_net_refused(self):
        from types import SimpleNamespace
        from core.ui_port import net_admin as na
        from core.ui_port.commands import COMMANDS
        why = na.refusal(COMMANDS['cfg.set'], 'net', 'admin', {'area': 'global_rights', 'value': {}},
                         SimpleNamespace(account='MD5ADM'))
        self.assertTrue(why, 'cfg.set global_rights from the net must be refused')


if __name__ == '__main__':
    unittest.main()
