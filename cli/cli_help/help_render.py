"""
Output of the CLI help (pure functions, no CLI object needed): packet radio friendly,
lines <= 79 chars, CR line ends, no tabs, no padding.

    ?               short_list()     command names (unchanged format)
    ? <cmd>         one_line()       one line: NAME (short form)  one-liner
    HELP            help_list()      commands with one-liner, grouped by area, hint line
    HELP <cmd> [s]  detail_page()    syntax, text, examples, sysop part, access, see also
    HELP INDEX      index_page()     commands with a help file and topics
"""
from cli.cli_help.registry import AREAS, ACCESS_SYSOP
from fnc.str_fnc import zeilenumbruch

MAX_COLS = 79

AREA_TITLES = {
    'general': 'General', 'node': 'Node / connect', 'mh': 'MH / heard', 'stat': 'Statistics',
    'info': 'Info', 'user': 'User data', 'aprs': 'APRS', 'cli': 'CLI settings', 'game': 'Games',
    'routing': 'Routing (NET/ROM, FlexNet)', 'ip': 'IP', 'bbs': 'BBS / mail', 'mcast': 'Multicast',
    'conv': 'Converse', 'sysop': 'Sysop',
}

# Umlauts etc. for user encodings that cannot show them (otherwise dropped by 'ignore');
# DefaultCLI.send_output uses it for every output (KOORDINATION>CLI-75 A)
_TRANSLIT = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss',
             'é': 'e', 'è': 'e', 'ê': 'e', 'á': 'a', 'à': 'a', 'ó': 'o', 'ú': 'u', 'ñ': 'n', 'ç': 'c',
             '–': '-', '—': '-', '„': '"', '“': '"', '”': '"', '‚': "'", '‘': "'", '’': "'", '…': '...',
             # chart and line graphics of the CLI outputs (BWSTAT, PSTAT, history, PATH)
             '█': '#', '▀': '#', '▄': '#', '─': '-', '│': '|', '·': '.', '×': 'x', '°': 'o'}


UNSHOWN = '?'      # GCV-91: a character without a spelling (Cyrillic in CP437, ...) - visible, never dropped


def transliterate_count(text: str, encoding: str):
    """ (text, n): characters the user encoding cannot show spelled out (ae, #, ...); a character without a
        spelling becomes UNSHOWN, n counts those (GCV-91: 'ignore' dropped them silently, RU/UA as blanks).
        An unknown encoding name: the text unchanged. """
    try:
        text.encode(encoding)
        return text, 0
    except LookupError:
        return text, 0
    except UnicodeEncodeError:          # some characters cannot be shown: per character below
        pass
    out, n = [], 0
    for ch in text:
        try:
            ch.encode(encoding)
            out.append(ch)
        except UnicodeEncodeError:
            rep = _TRANSLIT.get(ch)
            if rep is None:
                rep, n = UNSHOWN, n + 1
            out.append(rep)
    return ''.join(out), n


def transliterate(text: str, encoding: str) -> str:
    """ Replace characters the user encoding cannot show (help texts and every CLI output). """
    return transliterate_count(text, encoding)[0]


def short_form(name: str, min_len: int) -> str:
    """ 'CONNECT', 1 -> 'C'; '' if there is no shorter priority form. """
    if min_len and 0 < min_len < len(name):
        return name[:min_len]
    return ''


def title(name: str, min_len: int) -> str:
    sf = short_form(name, min_len)
    return f'{name} ({sf})' if sf else name


def fit_lines(lines) -> list:
    """ Free text is wrapped at word boundaries, indented lines (syntax, examples) are cut. """
    out = []
    for line in lines:
        line = line.rstrip().replace('\t', ' ')
        if len(line) <= MAX_COLS:
            out.append(line)
        elif line.startswith(' '):
            out.append(line[:MAX_COLS])
        else:
            out.extend(zeilenumbruch(line, MAX_COLS, '\n').split('\n'))
    return out


def short_list(names, prefix='') -> str:
    """ '?' output: unchanged format of the old cmd_shelp (names only). """
    ret = '\r # '
    c = 0
    for k in sorted(names):
        ret += (k + ' ')
        if len(ret) - c > 60:
            ret += '\r # '
            c += 60
    ret += '\r\r'
    return ret


def one_line(name: str, min_len: int, short: str) -> str:
    head = title(name, min_len)
    line = f'{head:13} {short}' if short else head
    return '\r' + fit_lines([line])[0] + '\r'


def help_list(entries, prefix='', heading='Help', hint=True) -> str:
    """ entries: [(name, area, short)], short '' = not listed (as before).
        Grouped by area in AREAS order; inside a group alphabetical. """
    groups = {}
    for name, area, short in entries:
        if not short:
            continue
        groups.setdefault(area if area in AREAS else 'general', []).append((name, short))
    ret = f'\r=== {heading} ===\r'
    for area in AREAS:
        if area not in groups:
            continue
        if len(groups) > 1:
            ret += f'-- {AREA_TITLES.get(area, area)} --\r'
        for name, short in sorted(groups[area]):
            ret += fit_lines([' {}{:10} = {}'.format(prefix, name, short)])[0] + '\r'
    if hint:
        ret += f' {prefix}? <cmd> = one line, {prefix}HELP <cmd> = details, {prefix}HELP INDEX = topics\r'
    return ret + '\r'


HELP_WIDTH = 79      # R66: short HELP, no line longer than this (data saving like MH)


def help_names(entries, prefix='', heading='Help', hint=True, width=HELP_WIDTH) -> str:
    """ R66 short HELP: per group only the names, in columns, at most `width` characters a line and no
        blank at the line end. Same entries and the same rule as help_list (short '' = not listed). """
    groups = {}
    for name, area, short in entries:
        if not short:
            continue
        groups.setdefault(area if area in AREAS else 'general', []).append(prefix + name)
    ret = f'\r=== {heading} ===\r'
    if groups:
        col = max(len(n) for names in groups.values() for n in names) + 2
        per_line = max(1, (width - 1 + 2) // col)
        for area in AREAS:
            if area not in groups:
                continue
            if len(groups) > 1:
                ret += f'-- {AREA_TITLES.get(area, area)} --\r'
            names = sorted(groups[area])
            for i in range(0, len(names), per_line):
                ret += (' ' + ''.join(n.ljust(col) for n in names[i:i + per_line])).rstrip() + '\r'
    if hint:
        ret += f' {prefix}HELP <cmd> = details, {prefix}HELP ALL = all with text, {prefix}HELP INDEX = topics\r'
    return ret + '\r'


def access_line(access: str) -> str:
    return 'Access: sysop (SYS login)' if access == ACCESS_SYSOP else 'Access: by user level'


def visible_subs(page, is_sysop=False) -> list:
    """ Sub topics with text for this reader (a sub with only @sysop lines is hidden for users) """
    if page is None:
        return []
    return sorted(s for s, sec in page.subs.items() if sec.body or (is_sysop and sec.sysop))


def detail_page(name: str, min_len: int, short: str, page=None, sub: str = '', is_sysop=False,
                access='') -> str:
    """ Detail page of a command; page = HelpPage or None (only the one-liner then). """
    lines = [f'=== {title(name, min_len)}{(" " + sub) if sub else ""} ===']
    if page is not None and sub:
        section = page.subs.get(sub.upper())
        lines += section.body
        if is_sysop:
            lines += section.sysop
    else:
        if page is not None and page.syntax:
            lines.append('Syntax: ' + page.syntax[0])
            lines += ['        ' + s for s in page.syntax[1:]]
        text = page.main.body if page is not None else []
        if text:
            lines += text
        elif short:
            lines.append(short)
        if page is not None and is_sysop:
            lines += page.main.sysop
        subs = visible_subs(page, is_sysop)
        if subs:
            lines.append('More: ' + ', '.join(f'HELP {name} {s}' for s in subs))
        foot = access_line(access)
        if page is not None and page.see:
            foot = f'{foot:27}See also: ' + ', '.join(page.see)
        lines.append(foot)
    return '\r' + '\r'.join(fit_lines(lines)) + '\r'


def topic_page(name: str, page, is_sysop=False) -> str:
    lines = [f'=== {name.upper()} ===']
    if page.short and not page.main.body:
        lines.append(page.short)
    lines += page.main.body
    if is_sysop:
        lines += page.main.sysop
    return '\r' + '\r'.join(fit_lines(lines)) + '\r'


def index_page(cmd_names, topics) -> str:
    """ HELP INDEX: commands with a help page, then topics; 7 per line like TNN. """
    def rows(names):
        names = sorted(names)
        return [' ' + ' '.join(f'{n:10}' for n in names[i:i + 7]).rstrip() for i in range(0, len(names), 7)]
    lines = ['HELP - Index:'] + rows(cmd_names)
    if topics:
        lines += ['Topics:'] + rows(topics)
    return '\r' + '\r'.join(lines) + '\r'


def no_help(text: str) -> str:
    return f"\rNo HELP available for '{text}'.\r"
