import cli  # noqa: F401
import os
import unittest

from cli.cli_help.help_store import HelpStore, parse_help, lint_help
from cli_fake import make_cli, CLI_TYPES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELP_DIR = os.path.join(ROOT, 'data', 'help')
# languages that must be complete (others fall back to en)
REQUIRED_LANGS = ('en', 'de')


def _help_files():
    for dirpath, _dirs, files in os.walk(HELP_DIR):
        for name in files:
            if name.endswith('.txt') and name != 'README.txt':
                yield os.path.join(dirpath, name)


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def _declared():
    """ {help key: CliCmd} of all CLI types (only declared commands, see cli_help.registry) """
    ret = {}
    for typ in CLI_TYPES:
        c, _sent = make_cli(typ, allowed=[])
        for meta in c.cmd_meta.values():
            ret.setdefault(meta.key, meta)
    return ret


def _all_cmd_names():
    names = set()
    for typ in CLI_TYPES:
        c, _sent = make_cli(typ, allowed=[])
        names.update(c._command_set.keys())
    return names


class TestShippedHelpFiles(unittest.TestCase):
    """ data/help/<lang>/: the shipped help pages (DEV-CLI B3) """

    def test_lint_free(self):
        files = list(_help_files())
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=os.path.relpath(path, ROOT)):
                self.assertEqual([], lint_help(_read(path)))

    def test_every_declared_command_has_en_and_de(self):
        declared = _declared()
        self.assertIn('connect', declared)
        for key, meta in declared.items():
            if meta.hidden:
                continue
            for lang in REQUIRED_LANGS:
                path = os.path.join(HELP_DIR, lang, key + '.txt')
                with self.subTest(cmd=meta.name, lang=lang):
                    self.assertTrue(os.path.isfile(path), path)
                    page = parse_help(_read(path), path)
                    self.assertTrue(page.short)
                    self.assertTrue(page.syntax)
                    for sub in meta.subs:
                        self.assertIn(sub, page.subs)

    def test_no_todo_marks(self):
        # skeletons from tests/cli_gen.py carry 'TODO' until the page is written
        for path in _help_files():
            with self.subTest(path=os.path.relpath(path, ROOT)):
                body = [ln for ln in _read(path).split('\n') if not ln.startswith('#')]
                self.assertNotIn('TODO', '\n'.join(body))

    def test_generator_skeleton(self):
        # tests/cli_gen.py: a skeleton passes lint and the syntax/sub checks, but not test_no_todo_marks
        import cli_gen
        from cli.cli_help.registry import CliCmd
        meta = CliCmd('NEWCMD', 3, 'cmd_x', short='New command for the test', subs=('LIST',))
        for lang in cli_gen.HELP_LANGS:
            with self.subTest(lang=lang):
                text = cli_gen.help_skeleton(meta, lang)
                self.assertEqual([], lint_help(text))
                page = parse_help(text, 'newcmd.txt')
                self.assertTrue(page.short)
                self.assertTrue(page.syntax)
                self.assertIn('LIST', page.subs)
                self.assertIn('TODO', text)
        self.assertEqual([], cli_gen.missing_help())

    def test_en_de_same_files(self):
        def rel(lang):
            base = os.path.join(HELP_DIR, lang)
            return {os.path.relpath(p, base) for p in _help_files() if p.startswith(base + os.sep)}
        self.assertEqual(rel('en'), rel('de'))

    def test_see_names_exist(self):
        names = _all_cmd_names()
        topics = set(os.listdir(os.path.join(HELP_DIR, 'en', 'topics')))
        for path in _help_files():
            for see in parse_help(_read(path), path).see:
                with self.subTest(path=os.path.relpath(path, ROOT), see=see):
                    self.assertTrue(see in names or see.lower() + '.txt' in topics, see)

    def test_store_reads_shipped_files(self):
        store = HelpStore(HELP_DIR + os.sep, os.path.join(ROOT, 'no_such_dir') + os.sep)
        self.assertTrue(store.get_page('connect', 0).short)
        self.assertIn('VIA', store.get_page('connect', 1).subs)
        # language without files falls back to en
        self.assertEqual(store.get_page('mh', 2).short, store.get_page('mh', 1).short)
        self.assertIn('ABBREV', store.list_topics(1))


if __name__ == '__main__':
    unittest.main()
