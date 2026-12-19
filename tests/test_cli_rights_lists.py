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


# Commands in the table of a CLI type that are deliberately NOT in its default right list
# (measured 2026-12-19, ai-dev af320126). A new command missing from a list fails
# test_new_commands_in_lists: add it to the CLI_DEF_CMD_* list of cli/cli_const.py or, if it must
# stay hidden by default, here with a reason.
NOT_IN_LIST = {
    'NODE': {'TNLOG'},                                  # sysop only, via get_allowed_cmds
    'SYSOP': {'ACHAT', 'AMSGS', 'ACLEAR'},              # APRS chat not on the sysop terminal
    'BOX': {'ECHO', 'CONNECT', 'C!', 'MH', 'LMH', 'AXIP', 'DXLIST', 'ATR', 'PORT', 'SEC', 'MONITOR'},
    'MCAST': {'ECHO', 'CONNECT', 'C!', 'CONV', 'PSTAT', 'BWSTAT', 'CSTAT', 'WX', 'MH', 'LMH', 'AXIP',
              'DXLIST', 'CHIST', 'ATR', 'PATH', 'PORT', 'LCSTATUS', 'RTT', 'ACHAT', 'AMSGS', 'ACLEAR',
              'GAME', 'POKER', 'SYS', 'LOGOUT', 'SEC', 'MONITOR', 'ALIAS'},
}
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
            missing = table - set(lst) - NOT_IN_LIST.get(typ, set())
            self.assertEqual(missing, set(), f'{typ}: new command(s) not in CLI_DEF_CMD_{typ}')
            stale = set(lst) - table - EXTRA_IN_LIST.get(typ, set())
            self.assertEqual(stale, set(), f'{typ}: list entries without a command')
            for name in NOT_IN_LIST.get(typ, set()):
                self.assertIn(name, table, f'{typ}: NOT_IN_LIST entry {name} has no command')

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
