"""
Help files of the CLI help system: lookup, parser, cache.

Files (UTF-8, lines <= 79 chars, no tabs):
    data/help/<lang>/<key>.txt                 shipped with PoPT (in the repository)
    data/help/<lang>/topics/<name>.txt         topics without a command (HELP <topic>, HELP INDEX)
    data/userdata/help/<lang>/...              sysop overrides, same layout (never shipped/overwritten)
<lang> = LANG_IND key in lower case (de, en, nl, ...). Lookup order for one key:
    override/<user lang>, shipped/<user lang>, override/en, shipped/en.

Format: free text plus a few marks at the start of a line ('#' at the start = comment):
    @short <one-liner>     for '? <cmd>' and the HELP list
    @syntax <line>         syntax line, several allowed
    @see <a, b, ...>       see also
    @sysop                 following lines only for sysops (until @sub / @sysop / end)
    @sub <NAME>            sub topic 'HELP <cmd> <NAME>' (own text and @sysop part)
The command name, short form and access line come from the registry, not from the file.

Files are read on first use and cached; the modification time is checked on every lookup, so a
changed sysop file works without restart. Read errors are logged once and treated as 'no file'.
"""
import os
import threading

from cfg.bundled import bundled_dir
from cfg.constant import CFG_data_path, CFG_usertxt_path, LANG_IND
from cfg.logger_config import logger

HELP_DIR      = 'help/'
TOPIC_DIR     = 'topics/'
SHIPPED_BASE  = bundled_dir(CFG_data_path + HELP_DIR)          # data/help/ (R53: also from a one-file exe)
OVERRIDE_BASE = CFG_data_path + CFG_usertxt_path + HELP_DIR    # data/userdata/help/
FALLBACK_LANG = 'en'
MAX_COLS      = 79
MARKS         = ('@short', '@syntax', '@see', '@sysop', '@sub')

_LANG_DIR = {v: k.lower() for k, v in LANG_IND.items()}


def lang_dir(lang_index) -> str:
    try:
        return _LANG_DIR.get(int(lang_index), FALLBACK_LANG)
    except (TypeError, ValueError):
        return FALLBACK_LANG


class HelpSection:
    __slots__ = ('body', 'sysop')

    def __init__(self):
        self.body = []
        self.sysop = []


class HelpPage:
    """ Parsed help file. main = section without @sub, subs = {NAME: HelpSection}. """
    __slots__ = ('short', 'syntax', 'see', 'main', 'subs', 'path')

    def __init__(self, path=''):
        self.short = ''
        self.syntax = []
        self.see = []
        self.main = HelpSection()
        self.subs = {}
        self.path = path


def parse_help(text: str, path: str = '') -> HelpPage:
    page = HelpPage(path)
    section = page.main
    in_sysop = False
    text = text.lstrip('﻿').replace('\r\n', '\n').replace('\r', '\n')
    for line in text.split('\n'):
        line = line.rstrip()
        if line.startswith('#'):
            continue
        if line.startswith('@'):
            mark, _, rest = line.partition(' ')
            rest = rest.strip()
            if mark == '@short':
                page.short = rest
                continue
            if mark == '@syntax':
                page.syntax.append(rest)
                continue
            if mark == '@see':
                page.see = [s.strip() for s in rest.split(',') if s.strip()]
                continue
            if mark == '@sysop':
                in_sysop = True
                continue
            if mark == '@sub':
                section = page.subs.setdefault(rest.upper(), HelpSection())
                in_sysop = False
                continue
            # unknown mark: shown as text (lint reports it)
        (section.sysop if in_sysop else section.body).append(line)
    for sec in [page.main] + list(page.subs.values()):
        for lines in (sec.body, sec.sysop):
            while lines and not lines[0]:
                lines.pop(0)
            while lines and not lines[-1]:
                lines.pop()
    return page


def lint_help(text: str) -> list:
    """ Problems of a help file (tests / sysop check): long lines, tabs, unknown marks, a second
        @short or @see (parse_help keeps only the last one: '@see A' + '@see B' loses A). """
    problems = []
    single = {}                 # '@short'/'@see' -> first line number
    for nr, line in enumerate(text.lstrip('﻿').replace('\r\n', '\n').split('\n'), start=1):
        if line.startswith('#'):
            continue
        if '\t' in line:
            problems.append(f'{nr}: tab')
        if len(line.rstrip()) > MAX_COLS:
            problems.append(f'{nr}: {len(line.rstrip())} chars > {MAX_COLS}')
        if line.startswith('@') and line.split(' ', 1)[0] not in MARKS:
            problems.append(f'{nr}: unknown mark {line.split(" ", 1)[0]}')
        if line.startswith('@short') and not line[6:].strip():
            problems.append(f'{nr}: empty @short')
        mark = line.split(' ', 1)[0]
        if mark in ('@short', '@see'):
            if mark in single:
                problems.append(f'{nr}: second {mark} (line {single[mark]}): one line, e.g. @see A, B')
            single.setdefault(mark, nr)
    return problems


class HelpStore:
    def __init__(self, shipped_base=SHIPPED_BASE, override_base=OVERRIDE_BASE):
        self._bases = (override_base, shipped_base)
        self._cache = {}            # path -> (mtime, HelpPage)
        self._failed = set()
        self._lock = threading.Lock()

    def _candidates(self, rel: str, lang_index):
        langs = [lang_dir(lang_index)]
        if langs[0] != FALLBACK_LANG:
            langs.append(FALLBACK_LANG)
        for lang in langs:
            for base in self._bases:
                yield os.path.join(base, lang, rel)

    def _load(self, path: str):
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return None
        with self._lock:
            cached = self._cache.get(path)
            if cached and cached[0] == mtime:
                return cached[1]
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                page = parse_help(f.read(), path)
        except OSError as ex:
            if path not in self._failed:
                self._failed.add(path)
                logger.warning(f'CLI help: cannot read {path}: {ex}')
            return None
        with self._lock:
            self._cache[path] = (mtime, page)
        return page

    def get_page(self, key: str, lang_index=1):
        """ Help page of a command (help key), or None. """
        for path in self._candidates(key + '.txt', lang_index):
            page = self._load(path)
            if page is not None:
                return page
        return None

    def get_topic(self, name: str, lang_index=1):
        name = name.lower()
        if not name or not all(ch.isalnum() or ch == '_' for ch in name):
            return None
        for path in self._candidates(TOPIC_DIR + name + '.txt', lang_index):
            page = self._load(path)
            if page is not None:
                return page
        return None

    def get_short(self, key: str, lang_index=1) -> str:
        """ @short of the user language only (no English fallback): '' if none. """
        lang = lang_dir(lang_index)
        for base in self._bases:
            page = self._load(os.path.join(base, lang, key + '.txt'))
            if page is not None and page.short:
                return page.short
        return ''

    def list_topics(self, lang_index=1) -> list:
        names = set()
        langs = {lang_dir(lang_index), FALLBACK_LANG}
        for base in self._bases:
            for lang in langs:
                folder = os.path.join(base, lang, TOPIC_DIR)
                try:
                    entries = os.listdir(folder)
                except OSError:
                    continue
                for entry in entries:
                    if entry.endswith('.txt'):
                        names.add(entry[:-4].upper())
        return sorted(names)

    def has_page(self, key: str, lang_index=1) -> bool:
        return self.get_page(key, lang_index) is not None


HELP_STORE = HelpStore()
