"""
CLI commands HELP and ? (help system, DEV-CLI P0; TNN like):

    ?                   list of the allowed commands (names)
    ? <cmd>             one line: name, short form, one-liner
    HELP                allowed command names, grouped, in columns (R66: short, at most 79 characters)
    HELP ALL            allowed commands with one-liner, grouped (the long list)
    HELP <cmd> [<sub>]  detail page from data/help/<lang>/<key>.txt (sysop part only for sysops)
    HELP INDEX          commands with a help page and topics
    HELP <topic>        data/help/<lang>/topics/<topic>.txt

Help is only given for commands the user may use: anything else gets "No HELP available" (TNN),
so the help never tells which sysop commands exist.
"""
import os

from cli.cli_help import help_render as render
from cli.cli_help.help_store import HELP_STORE, lang_dir
from cli.cli_help.registry import CliCmd, default_help_key, ACCESS_RIGHTS
from cli.cli_modulBase import CliModulBase
from fnc.str_fnc import get_strTab


class CliCmdHelp(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py)
    CLI_CMDS = (
        CliCmd('HELP', 1, 'cmd_help',  short_key='help', area='general'),
        CliCmd('?',    0, 'cmd_shelp', short_key='cmd_shelp', area='general'),
    )

    def __init__(self, cli_main, store=None):
        super().__init__(cli_main=cli_main)
        self._store = store or HELP_STORE

    # ---- helpers ---------------------------------------------------------
    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').split()
        return words

    @property
    def _lang(self):
        return self._cliMain.cli_lang

    def _prefix(self) -> str:
        return self._cliMain.prefix.decode('UTF-8', 'ignore')

    def _is_sysop(self) -> bool:
        return bool(getattr(self._cliMain, 'is_sysop_auth', False))

    def _meta(self, name):
        return self._cliMain.cmd_meta.get(name)

    def _key(self, name) -> str:
        meta = self._meta(name)
        return meta.key if meta else default_help_key(name)

    def _short(self, name) -> str:
        """ One-liner: help file (user language), old string table text, help file (EN), table text. """
        meta = self._meta(name)
        key = self._key(name)
        short = self._store.get_short(key, self._lang)
        if not short and meta is not None and meta.short_key:
            short = get_strTab(meta.short_key, self._lang, warning=False)
        if not short:
            page = self._store.get_page(key, self._lang)
            short = page.short if page is not None else ''
        if not short:
            short = self._cliMain.command_set[name][2] or (meta.short if meta else '')
        return short

    def _out(self, text: str) -> str:
        return render.transliterate(text, self._get_encoding()[0])

    def _listed(self, allowed) -> list:
        return [n for n in allowed if not (self._meta(n) and self._meta(n).hidden)]

    # ---- commands --------------------------------------------------------
    def cmd_help(self):
        words = self._words()
        allowed = list(self._cliMain.get_allowed_cmds())
        if not words or (len(words) == 1 and words[0].upper() == 'ALL' and 'ALL' not in allowed):
            entries = []
            for name in self._listed(allowed):
                if not self._cliMain.command_set[name][2]:
                    continue                # no table text: not listed (as before)
                meta = self._meta(name)
                entries.append((name, meta.area if meta else 'general', self._short(name)))
            # R66: HELP = names only (short), HELP ALL = every name with its one-liner (the old list)
            show = render.help_list if words else render.help_names
            return self._out(show(entries, self._prefix(), self._getTabStr_CLI('help'), hint='HELP' in allowed))
        arg = words[0].upper()
        if arg == 'INDEX' and len(words) == 1 and 'INDEX' not in allowed:
            names = [n for n in self._listed(allowed) if self._store.has_page(self._key(n), self._lang)]
            return self._out(render.index_page(names, self._store.list_topics(self._lang)))
        hits = self._cliMain.resolve(arg, allowed)
        if len(hits) == 1:
            return self._out(self._detail(hits[0], words[1:]))
        topic = self._store.get_topic(arg, self._lang)
        if topic is not None:
            return self._out(render.topic_page(arg, topic, self._is_sysop()))
        if len(hits) > 1:
            return (f"\r # {self._getTabStr_CLI('cmd_not_known')}"
                    f"\r # {(' '.join(hits))} ?\r")
        return render.no_help(' '.join(words))

    def _detail(self, name, rest) -> str:
        meta = self._meta(name)
        min_len = self._cliMain.command_set[name][0]
        page = self._store.get_page(self._key(name), self._lang)
        access = meta.access if meta else ACCESS_RIGHTS
        sub = ''
        if rest:
            sub = rest[0].upper()
            if sub not in render.visible_subs(page, self._is_sysop()):
                return render.no_help(f'{name} {rest[0]}')
        return render.detail_page(name, min_len, self._short(name), page, sub=sub,
                                  is_sysop=self._is_sysop(), access=access)

    def page_text(self, name: str, sub: str = '', fallback_en: bool = True) -> str:
        """ Rendered help page of a command for its own sub help ('SEC ?', 'GAME ?', '//H').
            '' = no page (the caller keeps its old text). fallback_en=False: only a page in
            the user's language (the old text may be translated, an EN page would not be). """
        name = str(name).upper()
        if name not in self._cliMain.command_set:
            return ''
        page = self._store.get_page(self._key(name), self._lang)
        if page is None:
            return ''
        if not fallback_en and os.sep + lang_dir(self._lang) + os.sep not in page.path:
            return ''
        sub = str(sub or '').upper()
        if sub and sub not in render.visible_subs(page, self._is_sysop()):
            return ''
        meta = self._meta(name)
        return self._out(render.detail_page(name, self._cliMain.command_set[name][0], self._short(name), page,
                                            sub=sub, is_sysop=self._is_sysop(),
                                            access=meta.access if meta else ACCESS_RIGHTS))

    def cmd_shelp(self):
        words = self._words()
        allowed = list(self._cliMain.get_allowed_cmds())
        if not words:
            return render.short_list(self._listed(allowed))
        hits = self._cliMain.resolve(words[0].upper(), allowed)
        if len(hits) == 1:
            name = hits[0]
            return self._out(render.one_line(name, self._cliMain.command_set[name][0], self._short(name)))
        if len(hits) > 1:
            return (f"\r # {self._getTabStr_CLI('cmd_not_known')}"
                    f"\r # {(' '.join(hits))} ?\r")
        return render.no_help(words[0])
