"""
R73 RE-DOLLAR, core/net_inventory, core/sysprofile, core/routing, core/netgraph, cli/*, cfg/station_text_cfg: the
patterns end in \\Z. Their input comes split or stripped (no legitimate trailing newline); login_pw looks at the
last line with '\\r' and '\\n' already taken out, so a prompt from a BBS (ending in CR) is read as before.
"""
import unittest

from re_dollar_helper import check_patterns

CASES = (
    ('core.net_inventory.profiles', '_ID_RE', 'linbpq'),
    ('core.net_inventory.profiles', '_VERSION_RE', '6.0.24'),
    ('core.sysprofile.loader', '_ID_RE', 'linbpq'),
    ('core.sysprofile.loader', '_VERSION_SPEC_RE', '>=6.0'),
    ('core.routing.tnb_import', '_IP_RE', '192.0.2.1/24'),
    ('core.routing.ip.ip_config', 'SERVER_TELNET', 'telnet.1'),
    ('core.netgraph.model', '_CALL_RE', 'MD1ABC-1'),
    ('core.netgraph.model', '_ALIAS_RE', 'MDNOD'),
    ('cli.cli_alias', '_TYPE_RE', 'NODE'),
    ('cli.cli_commands.cli_cmd_myHeard', 'MH_PATTERN', 'MD1*'),
    ('cli.cli_main.login_pw', '_RE_BAYCOM', '1 2 3 4 5'),
    ('cli.cli_main.login_pw', '_RE_MD5', '[1234567890]'),
    ('cli.cli_main.login_profile', '_CMD_RE', 'PW'),
    ('cli.cli_main.login_profile', '_OK_RE', 'Ok'),
    ('cfg.station_text_cfg', '_NAME_RE', 'ctext'),
    ('cfg.station_text_cfg', '_HHMM_RE', '09:30'),
)


class Patterns(unittest.TestCase):
    def test_trailing_newline(self):
        check_patterns(self, CASES)


class LoginPromptLikeBefore(unittest.TestCase):
    def test_prompt_with_cr_and_lf(self):
        from cli.cli_main import login_pw
        for text in ('MD1BBS> 1 2 3 4 5\r', 'MD1BBS> 1 2 3 4 5\r\n', 'Welcome\rMD1BBS> 1 2 3 4 5 [1234567890]\n'):
            with self.subTest(text=text):
                got = login_pw.parse_login_prompt(text)
                self.assertEqual(got['baycom'], [1, 2, 3, 4, 5])


if __name__ == '__main__':
    unittest.main()
