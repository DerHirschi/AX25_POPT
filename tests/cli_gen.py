"""
Developer tool: keep the default right lists CLI_DEF_CMD_<type> (cli/cli_const.py) in step with the
command declarations. Never runs inside PoPT; builds every CLI type with tests/cli_fake.py.

A command belongs in the list of every CLI type that registers it, except the types named in its
CliCmd(..., deny=...) (cli/cli_help/registry.py). The tool

  * adds missing names at the end of the list (one line each, nothing else in the file changes),
  * only reports list entries without a command (removing a right is a decision, not a fix),
  * reports a name that is in a list although its declaration denies it,
  * appends one new version to CLI_RIGHTS_MIGRATION with the added commands (stored right levels
    of existing installations), except commands with level='sysop' (never by default),
  * creates a help page skeleton data/help/<lang>/<key>.txt (en, de) for every declared command
    without one. The skeleton holds TODO marks: tests/test_cli_help_files.py fails until they are
    replaced by real text (existing pages are never touched).

Usage (from the repository root, in a test copy):  python3 tests/cli_gen.py [--check] [--baselines]
--check      changes nothing and returns 1 if a list or a help page would change.
--baselines  afterwards rewrites the golden files of test_cli_help_baseline.py and
             test_cli_rights_lists.py (review their diff before the commit).
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONST = os.path.join(ROOT, 'cli', 'cli_const.py')

# test name of the CLI type -> list name in cli/cli_const.py (CONV has its own table, kept by hand)
LISTS = {'NODE': 'CLI_DEF_CMD_NODE', 'SYSOP': 'CLI_DEF_CMD_SYSOP', 'BOX': 'CLI_DEF_CMD_BOX',
         'MCAST': 'CLI_DEF_CMD_MCAST'}


def plan() -> dict:
    """ {list name: {'add': [...], 'stale': [...], 'denied': [...]}} for the current declarations. """
    sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
    from cli_fake import make_cli
    from cli import cli_const
    from test_cli_rights_lists import EXTRA_IN_LIST     # known entries without a command
    out = {}
    for typ, list_name in LISTS.items():
        cli_obj, _sent = make_cli(typ)
        lst = getattr(cli_const, list_name)
        meta = cli_obj.cmd_meta
        table = list(cli_obj._command_set)
        wanted = [c for c in table if c not in meta or meta[c].in_default_list(cli_obj.cli_name)]
        out[list_name] = dict(
            add=[c for c in wanted if c not in lst],
            stale=[c for c in lst if c not in table and c not in EXTRA_IN_LIST.get(typ, set())],
            denied=[c for c in lst if c in table and c not in wanted],
        )
    return out


def add_to_list(src: str, list_name: str, names) -> str:
    """ Inserts the names as new lines before the closing bracket of 'list_name = [...]'. """
    m = re.search(r'^' + re.escape(list_name) + r'\s*=\s*\[', src, re.M)
    if m is None:
        raise ValueError(f'{list_name} not found')
    depth, i = 1, m.end()
    while depth:
        ch = src[i]
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
        elif ch == '#':                       # skip comments (may hold brackets)
            i = src.index('\n', i)
        i += 1
    close = i - 1
    line_start = src.rfind('\n', 0, close) + 1
    indent = ' ' * (len(src[line_start:close]) - len(src[line_start:close].lstrip()))
    if not src[line_start:close].strip():       # ']' on its own line: indent of the line before
        head = src[:line_start]
        tail = src[line_start:]
        prev = head.rstrip('\n').rsplit('\n', 1)[-1]
        indent = ' ' * (len(prev) - len(prev.lstrip()))
    else:
        head = src[:close].rstrip()
        if not head.endswith(','):
            head += ','
        head += '\n'
        tail = indent + src[close:]
    new = ''.join(f"{indent}'{n}',\n" for n in names)
    return head + new + tail


def append_migration(src: str, names) -> str:
    """ Adds (next version, 'no_login'|'with_login', [names]) at the end of CLI_RIGHTS_MIGRATION. """
    from cli import cli_const
    table = tuple(getattr(cli_const, 'CLI_RIGHTS_MIGRATION', ()))
    known = {n for e in table for n in e[2]}     # e[3] (optional): the levels
    meta = _all_meta()
    by_key = {}
    for name in names:
        level = getattr(meta.get(name), 'level', '')
        if name in known or level == 'sysop':
            continue
        by_key.setdefault('with_login' if level == 'login' else 'no_login', []).append(name)
    version = max([e[0] for e in table] or [0])
    for key, cmds in sorted(by_key.items()):
        version += 1
        m = re.search(r'^CLI_RIGHTS_MIGRATION\s*=\s*\(\n(.*?)^\)', src, re.M | re.S)
        if m is None:
            raise ValueError('CLI_RIGHTS_MIGRATION not found')
        line = "    ({}, '{}', [{}]),\n".format(version, key, ', '.join("'{}'".format(c) for c in cmds))
        src = src[:m.end(1)] + line + src[m.end(1):]
        print('CLI_RIGHTS_MIGRATION: v{} {} {}'.format(version, key, ' '.join(cmds)))
        if key == 'with_login':
            print('  note: new configs take CLI_DEF_CMD_ALL as no_login: add {} to the exclusion of '
                  'CLI_DEF_CMD_ALL and to the with_login defaults (like SEC)'.format(' '.join(cmds)))
    return src


HELP_DIR = os.path.join(ROOT, 'data', 'help')
HELP_LANGS = ('en', 'de')
TODO = 'TODO'
_HEAD = {'en': '# PoPT CLI help ({key}, en) - lines <= 79 chars, see data/help/README.txt',
         'de': '# PoPT CLI-Hilfe ({key}, de) - Zeilen <= 79 Zeichen, siehe data/help/README.txt'}


def help_skeleton(meta, lang: str) -> str:
    """ Help page skeleton for a CliCmd. Lint-free, but every TODO must be replaced by real text. """
    short = meta.short if (lang == 'en' and meta.short) else TODO
    lines = [_HEAD[lang].format(key=meta.key),
             '@short ' + short[:72],
             '@syntax {} {}'.format(meta.name, TODO),
             '{}: {}'.format(TODO, 'what the command does, one example' if lang == 'en'
                             else 'was der Befehl tut, ein Beispiel')]
    for sub in meta.subs:
        lines += ['@sub ' + sub, TODO]
    return '\n'.join(lines) + '\n'


def missing_help() -> list:
    """ [(path, text)] of the help pages that declared, not hidden commands lack. """
    out, seen = [], set()
    for meta in _all_meta().values():
        if meta.hidden or meta.key in seen:
            continue
        seen.add(meta.key)
        for lang in HELP_LANGS:
            path = os.path.join(HELP_DIR, lang, meta.key + '.txt')
            if not os.path.isfile(path):
                out.append((path, help_skeleton(meta, lang)))
    return out


def write_baselines() -> int:
    env = dict(os.environ, PYTHONPATH=ROOT + os.pathsep + os.path.join(ROOT, 'tests'))
    ret = 0
    for name in ('test_cli_help_baseline.py', 'test_cli_rights_lists.py'):
        ret |= subprocess.call([sys.executable, os.path.join(ROOT, 'tests', name), '--write'],
                               cwd=ROOT, env=env)
    return ret


def _all_meta() -> dict:
    from cli_fake import make_cli
    meta = {}
    for typ in LISTS:
        meta.update(make_cli(typ)[0].cmd_meta)
    return meta


def main(argv) -> int:
    check = '--check' in argv
    result = plan()
    changed = False
    with open(CONST, encoding='utf-8') as f:
        src = f.read()
    for list_name, r in result.items():
        if r['add']:
            changed = True
            print(f"{list_name}: add {' '.join(r['add'])}")
            src = add_to_list(src, list_name, r['add'])
        if r['stale']:
            print(f"{list_name}: entries without a command (not removed): {' '.join(r['stale'])}")
        if r['denied']:
            print(f"{list_name}: in the list despite deny= (not removed): {' '.join(r['denied'])}")
    added = []
    for r in result.values():
        added += [n for n in r['add'] if n not in added]
    if added:
        src = append_migration(src, added)
    if changed and not check:
        with open(CONST, 'w', encoding='utf-8') as f:
            f.write(src)
        print('written:', CONST)
    if not changed:
        print('right lists up to date')
    pages = missing_help()
    for path, text in pages:
        print('help page skeleton:', os.path.relpath(path, ROOT))
        if not check:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
    if pages and not check:
        print('fill in the TODO marks (tests/test_cli_help_files.py fails until then)')
    changed = changed or bool(pages)
    if '--baselines' in argv and not check:
        if write_baselines():
            return 2
    return 1 if (check and changed) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
