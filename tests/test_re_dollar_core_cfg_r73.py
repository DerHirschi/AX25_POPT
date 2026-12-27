"""
R73 RE-DOLLAR, core/pipe, core/console_*, cfg/cfg_fnc, cfg/cfg_transfer, cfg/schema, core/notify, gui/remote_connect:
the patterns end in \\Z. Three had an effect:
- core/notify/status_block._val keeps a character only if VALUE_RE matches it - '$' matched '\\n' (empty match
  before the newline), so a value with a newline made a line of its own in the status block;
- cfg/cfg_fnc.is_safe_call_dirname took 'MD1ABC\\n' (a folder name with a newline);
- cfg/cfg_transfer._URL (the local preview shows a URL only up to its host; a Telegram api_url holds the bot
  token): a URL with a '\\n' inside was not cut at all. It is re.S with \\Z now, so it is cut.
"""
import unittest

from re_dollar_helper import check_patterns

CASES = (
    ('core.pipe.paths', '_ID_RE', 'pipe_1'),
    ('core.console_node', '_HOST_NAME', 'node.example'),
    ('core.console_port', '_IFNAME', 'ax0'),
    ('core.console_cfg', '_PATH_PART', 'port_cfgs'),
    ('cfg.cfg_fnc', '_CALL_DIRNAME', 'MD1ABC-1'),
    ('cfg.schema.lookup', '_CALL', 'MD1ABC-1'),
    ('cfg.schema.lookup', '_TIME', '09:30'),
    ('cfg.schema.lookup', '_HOST', 'broker.example'),
    ('core.notify.status_block', 'KEY_RE', 'call'),
    ('core.notify.status_block', 'VALUE_RE', 'MD1ABC'),
    ('gui.remote_connect.connect_model', '_FP', 'a' * 64),
)


class Patterns(unittest.TestCase):
    def test_trailing_newline(self):
        check_patterns(self, CASES)


class Behaviour(unittest.TestCase):
    def test_status_value_has_no_newline(self):
        from core.notify import status_block
        self.assertEqual(status_block._val('MD1ABC'), 'MD1ABC')
        self.assertEqual(status_block._val('MD1ABC\nfwd=x'), 'MD1ABCfwdx')

    def test_preview_cuts_a_url_with_a_newline(self):
        from cfg import cfg_transfer
        for value in ('https://bot.example/abc', 'https://bot.example/abc\n', 'https://bot.example/abc\nsecret'):
            with self.subTest(value=value):
                self.assertEqual(cfg_transfer._show_value(('a', 'b'), value), '"https://bot.example/..."')

    def test_preview_never_shows_user_info(self):
        """ SECURITY>WEB-72 KANN 1: 'scheme://user:pass@host/x' only as 'scheme://host/...', with or without a path """
        from cfg import cfg_transfer
        for value in ('https://md1abc:geheim@bot.example/abc', 'https://md1abc:geheim@bot.example',
                      'mqtt://md1abc:geheim@broker.example:8883/x\n',
                      'mqtt://md1abc:ge@heim@broker.example/x', 'mqtt://md1abc:ge/heim@broker.example',
                      'mqtt://md1abc@broker.example'):     # SECURITY>WEB-74: '@' or '/' in the password
            with self.subTest(value=value):
                shown = cfg_transfer._show_value(('a', 'b'), value)
                for part in ('geheim', 'ge', 'heim', 'md1abc', 'broker'):
                    self.assertNotIn(part, shown)
                self.assertTrue(shown.endswith('://..."'), shown)
        self.assertEqual(cfg_transfer._show_value(('a', 'b'), 'https://bot.example/abc'), '"https://bot.example/..."')
        self.assertEqual(cfg_transfer._show_value(('a', 'b'), 'https://bot.example'), '"https://bot.example"')
        self.assertEqual(cfg_transfer._show_value(('a', 'b'), 'kein Link'), '"kein Link"')

    def test_pipe_id(self):
        from core.pipe import paths
        self.assertTrue(paths.pipe_id_ok('pipe_1'))
        self.assertFalse(paths.pipe_id_ok('pipe_1\n'))

    def test_call_dirname(self):
        """ a call becomes a folder and file name (data/userdata/<CALL>/): never one with a newline """
        from cfg import cfg_fnc
        self.assertTrue(cfg_fnc.is_safe_call_dirname('MD1ABC-1'))
        self.assertFalse(cfg_fnc.is_safe_call_dirname('MD1ABC\n'))

if __name__ == '__main__':
    unittest.main()
