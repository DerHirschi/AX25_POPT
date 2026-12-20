""" /help of the converse from help files (TNN convers.hlp idea), in the language of the user.

Files: data/help/<lang>/converse/<key>.txt, same format and lookup as the CLI help
(cli/cli_help/help_store.py): sysop overrides in data/userdata/help/<lang>/converse/ win,
a missing language falls back to English. <key> is the TNN help key of the command in
converse/commands.py COMMANDS (lower case), or the command name for sysop commands without one.

    /help            all commands (not the sysop ones for users) with their @short line
    /help <command>  syntax and text of that command (abbreviations like the converse itself)

The engine calls ConverseHelp.text(arg, user, lang_index) through its help_provider hook;
'' means: no file, the engine answers with its built-in command list.
"""
import textwrap

from cli.cli_help.help_render import transliterate
from cli.cli_help.help_store import HelpStore
from converse.commands import ConverseCommands

SUB_DIR   = 'converse/'
MIN_WIDTH = 40


def help_key(entry) -> str:
    name, _fnc, key, _sysop = entry
    return str(key or name).lower()


class ConverseHelp:
    def __init__(self, store=None):
        self._store = store if store is not None else HelpStore()

    def _page(self, entry, lang_index):
        return self._store.get_page(SUB_DIR + help_key(entry), lang_index)

    def text(self, arg: str, user, lang_index=1) -> str:
        """ Help text for the user, umlauts spelled out for 7-bit terminals ('' = no help file) """
        return transliterate(self._text(arg, user, lang_index), str(getattr(user, 'encoding', '') or 'UTF-8'))

    def _text(self, arg: str, user, lang_index=1) -> str:
        sysop = bool(getattr(user, 'sysop', False))
        width = max(int(getattr(user, 'width', 80) or 80), MIN_WIDTH) - 1
        word = str(arg or '').strip().split(' ', 1)[0].lstrip('/')
        if word:
            entry = ConverseCommands.resolve(word)
            if entry is None or (entry[3] and not sysop):
                return ''
            return self._detail(entry, lang_index, sysop)
        return self._index(lang_index, sysop, width)

    def _detail(self, entry, lang_index, sysop) -> str:
        page = self._page(entry, lang_index)
        if page is None:
            return ''
        lines = [f"*** /{entry[0]}: {page.short}" if page.short else f"*** /{entry[0]}"]
        lines += ['    ' + s for s in page.syntax]
        lines += page.main.body
        if sysop:
            lines += page.main.sysop
        return '\r'.join(lines) + '\r'

    def _index(self, lang_index, sysop, width) -> str:
        rows, seen = [], set()
        for entry in sorted(ConverseCommands.COMMANDS, key=lambda e: e[0]):
            if entry[0] == '?' or (entry[3] and not sysop):
                continue
            key = help_key(entry)
            if key in seen:
                continue            # aliases (/bye, /exit ...) are named in the page of /quit
            seen.add(key)
            page = self._page(entry, lang_index)
            if page is None:
                return ''           # incomplete files: the built-in list instead
            rows.append((page.syntax[0].split(' ')[0] if page.syntax else '/' + entry[0], page.short))
        rows.sort()
        col = max(len(name) for name, _ in rows) + 2
        out = []
        for name, short in rows:
            line = name.ljust(col) + short
            out.append(line if len(line) <= width else line[:width - 3] + '...')
        head = self._page(ConverseCommands.resolve('help'), lang_index)
        tail = textwrap.wrap(' '.join(head.main.body), width) if head is not None else []
        title = '*** ' + (head.syntax[0] if head is not None and head.syntax else '/help')
        return '\r'.join([title] + out + tail) + '\r'
