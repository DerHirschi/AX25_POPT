"""
Snapshot of the default right lists (cli/cli_const.py) per CLI type and of their union
CLI_DEF_CMD_ALL (default 'no_login' of the right levels). B8 builds them from the CliCmd
declarations; this test makes sure no list changes (no change of rights).
Rewrite only after a WANTED change of rights:  python3 tests/test_cli_rights_lists.py --write
"""
import json
import os
import sys
import unittest

from cli import cli_const as K

BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cli_rights_baseline.json')


def current() -> dict:
    return dict(
        BASIC=list(K.CLI_DEF_CMD_BASIC),
        CONV=list(K.CLI_DEF_CMD_CONV),
        SYSOP=list(K.CLI_DEF_CMD_SYSOP),
        NODE=list(K.CLI_DEF_CMD_NODE),
        BOX=list(K.CLI_DEF_CMD_BOX),
        MCAST=list(K.CLI_DEF_CMD_MCAST),
        ALL=list(K.CLI_DEF_CMD_ALL),
        ROUTING=list(K.CLI_ROUTING_CMDS),
        IP=list(K.CLI_IP_CMDS),
    )


# Commands in the table of a CLI type that are deliberately NOT in its default right list come from
# the declarations: CliCmd(..., deny=(<cli_name>, ...)) (cli/cli_help/registry.py). A new command
# missing from a list fails test_new_commands_in_lists: run  python3 tests/cli_gen.py  (adds it to
# the CLI_DEF_CMD_* lists) or, if it must stay out by default, give it deny=... with a reason.
# Measured before the switch to deny= (2026-12-19, ai-dev af320126 + ALIAS); kept as a guard.
NOT_IN_LIST_2026_12 = {
    'NODE': {'TNLOG', 'EXTPROC'},                       # sysop only, via get_allowed_cmds
    'SYSOP': {'ACHAT', 'AMSGS', 'ACLEAR'},              # APRS chat not on the sysop terminal
    'BOX': {'ECHO', 'CONNECT', 'C!', 'MH', 'LMH', 'AXIP', 'DXLIST', 'ATR', 'PORT', 'SEC', 'MONITOR'},
    'MCAST': {'ECHO', 'CONNECT', 'C!', 'CONV', 'PSTAT', 'BWSTAT', 'CSTAT', 'WX', 'MH', 'LMH', 'AXIP',
              'DXLIST', 'CHIST', 'ATR', 'PATH', 'PORT', 'LCSTATUS', 'RTT', 'ACHAT', 'AMSGS', 'ACLEAR',
              'GAME', 'POKER', 'SYS', 'LOGOUT', 'SEC', 'MONITOR', 'ALIAS'},
}


def not_in_list(cli_obj) -> set:
    """ Commands of this CLI object that its default right list leaves out (CliCmd.deny). """
    return {name for name, meta in cli_obj.cmd_meta.items()
            if name in cli_obj._command_set and not meta.in_default_list(cli_obj.cli_name)}


# Entries of a list that are not in the table of that CLI type but needed elsewhere:
# L/U/H/Q reach CLI_DEF_CMD_ALL only through the SYSOP list (CONV commands); OP is removed
# from the SYSOP table because it cannot side-stop.
EXTRA_IN_LIST = {'SYSOP': {'OP', 'L', 'U', 'H', 'Q'}}


class TestRightLists(unittest.TestCase):
    def test_lists_unchanged(self):
        with open(BASELINE, encoding='utf-8') as f:
            expected = json.load(f)
        got = current()
        self.assertEqual(sorted(got), sorted(expected))
        for key in expected:
            # same members, no duplicates; the order is not used by the rights check
            self.assertEqual(sorted(got[key]), sorted(expected[key]), key)
            self.assertEqual(len(set(got[key])), len(got[key]), f'duplicates in {key}')


    def test_new_commands_in_lists(self):
        """ Every command of a CLI type is in its default list or listed in NOT_IN_LIST. """
        from cli_fake import make_cli
        lists = dict(NODE=K.CLI_DEF_CMD_NODE, SYSOP=K.CLI_DEF_CMD_SYSOP, BOX=K.CLI_DEF_CMD_BOX,
                     MCAST=K.CLI_DEF_CMD_MCAST, CONV=K.CLI_DEF_CMD_CONV)
        for typ, lst in lists.items():
            cli_obj, _sent = make_cli(typ)
            table = set(cli_obj._command_set)
            denied = not_in_list(cli_obj) if typ != 'CONV' else set()
            missing = table - set(lst) - denied
            self.assertEqual(missing, set(), f'{typ}: new command(s) not in CLI_DEF_CMD_{typ}, '
                                             f'run python3 tests/cli_gen.py')
            stale = set(lst) - table - EXTRA_IN_LIST.get(typ, set())
            self.assertEqual(stale, set(), f'{typ}: list entries without a command')
            self.assertEqual(denied & set(lst), set(), f'{typ}: deny= but in CLI_DEF_CMD_{typ}')

    def test_deny_matches_old_measurement(self):
        """ The deny= declarations reproduce the hand-kept list of 2026-12 (no change of rights). """
        from cli_fake import make_cli
        for typ, expected in NOT_IN_LIST_2026_12.items():
            cli_obj, _sent = make_cli(typ)
            self.assertLessEqual(expected, not_in_list(cli_obj), typ)

    def test_rights_migration_append_only(self):
        """ CLI_RIGHTS_MIGRATION (stored right levels, DEV-Config): versions 1..n without gaps, known
            commands only, and entries once released never change (they run once per installation). """
        from cli_fake import make_cli
        released = (
            (1, 'no_login', ['ALIAS']),
            (2, 'no_login', ['UDB']),
        )
        table = tuple(K.CLI_RIGHTS_MIGRATION)
        self.assertEqual(table[:len(released)], released)
        self.assertEqual([e[0] for e in table], list(range(1, len(table) + 1)))
        known = set()
        for typ in ('NODE', 'SYSOP', 'BOX', 'MCAST'):
            known |= set(make_cli(typ)[0]._command_set)
        for entry in table:
            key, cmds = entry[1], entry[2]
            if len(entry) > 3:                      # optional levels (Audit T1: guest)
                self.assertTrue(entry[3] and not isinstance(entry[3], str), entry)
            self.assertIn(key, ('no_login', 'with_login'))
            if key == 'with_login' and entry[0] == 24:
                # R83-2 D2: function rights for an enumerated 'admin' (PRP / CLI function rights), no commands
                from prp.prp_const import PRP_FNC_TAB
                self.assertLessEqual(set(cmds), set(PRP_FNC_TAB) | set(K.CLI_FUNCTION_RIGHTS))
                continue
            self.assertLessEqual(set(cmds), known)
            if key == 'no_login':
                self.assertLessEqual(set(cmds), set(K.CLI_DEF_CMD_ALL))

    def test_basic_order_kept(self):
        """ CLI_DEF_CMD_BASIC goes into new configs (getNew_RightLevelTab): keep its order. """
        with open(BASELINE, encoding='utf-8') as f:
            self.assertEqual(K.CLI_DEF_CMD_BASIC, json.load(f)['BASIC'])


if __name__ == '__main__':
    if '--write' in sys.argv:
        with open(BASELINE, 'w', encoding='utf-8') as f:
            json.dump(current(), f, indent=1, sort_keys=True)
            f.write('\n')
        print('written:', BASELINE)
    else:
        unittest.main()
