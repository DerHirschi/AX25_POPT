"""
GCV-65 (doc, class C): in the APRS chat (ACHAT) a line with '//' runs as a normal CLI command
(cli_cmd_aprsChat.aprs_chat_state -> cliMain.exec_cmd) - '//NA <name>' stores the name in the user DB and the chat
stays open (the next line still goes to the chat). The help ACHAT (data/help/de|en/achat.txt) and the manual say so
now; this test holds the documented behaviour on the real link in the three forms of tests/cli_states_harness.py.
Only invented data: MD calls, loopback; nothing goes out on air (the chat line goes to the APRS spooler of S only).
"""
import time
import unittest

import cli  # noqa: F401  (import order)

HELP = {lang: f'data/help/{lang}/achat.txt' for lang in ('de', 'en')}


def udb_name(core, call):
    from UserDB.UserDBmain import USER_DB
    ent = USER_DB.get_entry(call, add_new=False)
    return None if not ent else {'Name': ent.Name}


class TestHelpNamesIt(unittest.TestCase):
    def test_help_names_cli_commands_and_na(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, path in HELP.items():
            with open(os.path.join(root, path), encoding='utf-8') as f:
                text = f.read()
            with self.subTest(lang=lang):
                self.assertIn('//NA <', text)
                self.assertTrue(all(len(line) <= 79 for line in text.splitlines()), lang)


try:
    from cli_states_harness import PairCase, form_classes, NODE_CALL, PROMPT
except ImportError:         # pragma: no cover - the harness is on the 207 base
    PairCase = None


if PairCase is not None:
    class _Chat(PairCase):
        USERS = {'MD1TAC': {'attrs': {'rights': 'basic', 'Name': ''}}}

        def stored(self, call, name):
            got = {}
            for _ in range(50):
                got = self.pair.hook('test_achat_cli_cmd_gcv65_tw:udb_name', call=call) or {}
                if got.get('Name') == name:
                    return got
                time.sleep(0.1)
            self.fail('%s: want name %r, stored %r' % (call, name, got))

        def test_na_in_the_chat_stores_the_name(self):
            s = self.pair.connect('MD1TAC', NODE_CALL)
            s.send('ACHAT MD2ABC 0')
            s.expect(r'//EXIT', msg='chat opened')
            s.send('//NA Otto')
            self.stored('MD1TAC', 'Otto')
            s.send('//EXIT')
            s.expect(PROMPT[NODE_CALL], msg='back at the node prompt after //EXIT: the chat was still open')
            s.disc()

    globals().update(form_classes(_Chat))


if __name__ == '__main__':
    unittest.main()
