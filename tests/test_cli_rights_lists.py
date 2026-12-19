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


if __name__ == '__main__':
    if '--write' in sys.argv:
        with open(BASELINE, 'w', encoding='utf-8') as f:
            json.dump(current(), f, indent=1, sort_keys=True)
            f.write('\n')
        print('written:', BASELINE)
    else:
        unittest.main()
