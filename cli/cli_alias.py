"""CLI command aliases (user decision N18, KOORDINATION>CLI-22).

The sysop defines own command aliases per CLI type, e.g. NODE: 'BBS' -> 'C MD2BOX'.
Config layout (main config key 'cli_alias', getter/setter by DEV-Config):

    {'NODE': {'BBS': 'C MD2BOX'}, 'SYSOP': {...}, ...}

Rules:
- An alias is one word: letters, digits, '-' and '_', 1..10 characters, upper case.
- A full command name always wins: an alias can never be named like a command of its CLI.
- An alias typed as its exact word (case does not matter) wins over a command abbreviation
  (user decision N99, TNN 'M' for the mailbox): with alias M, 'm' runs the alias, 'MH' stays MH.
  ALIAS + warns which abbreviations the alias replaces (abbreviated_by()). Ex works there are no
  aliases, so nothing changes. Any other word that is no alias goes through the command finder.
- The expansion is one command line (<= 79 characters). It runs with the rights of the
  user, exactly as if he had typed it; it is never expanded again (no alias chains).

No Tk, no PoPT imports: usable from the CLI, the config and the GUI.
"""
import re

ALIAS_MAX_LEN = 10
EXPANSION_MAX_LEN = 79
_ALIAS_RE = re.compile(r'^[A-Z0-9][A-Z0-9_-]{0,%d}$' % (ALIAS_MAX_LEN - 1))
_TYPE_RE = re.compile(r'^[A-Z]{1,10}\Z')


def norm_alias(alias) -> str:
    """'bbs ' -> 'BBS'; '' if it is no valid alias word."""
    if isinstance(alias, bytes):
        alias = alias.decode('ASCII', 'ignore')
    alias = str(alias or '').strip().upper()
    return alias if _ALIAS_RE.match(alias) else ''


def norm_expansion(text) -> str:
    """One command line: single spaces, no line breaks, <= 79 characters; '' if invalid."""
    if isinstance(text, bytes):
        text = text.decode('UTF-8', 'ignore')
    text = str(text or '')
    if '\r' in text or '\n' in text:
        return ''
    text = ' '.join(text.split())
    if not text or len(text) > EXPANSION_MAX_LEN or text.startswith('/'):
        return ''
    return text


def normalize_alias_cfg(raw) -> dict:
    """Config value -> {CLI type: {ALIAS: expansion}}; invalid entries are dropped."""
    result = {}
    if not isinstance(raw, dict):
        return result
    for typ, aliases in raw.items():
        typ = str(typ or '').strip().upper()
        if not _TYPE_RE.match(typ) or not isinstance(aliases, dict):
            continue
        clean = {}
        for alias, expansion in aliases.items():
            alias, expansion = norm_alias(alias), norm_expansion(expansion)
            if alias and expansion and expansion.split(' ', 1)[0].upper() != alias:
                clean[alias] = expansion
        if clean:
            result[typ] = clean
    return result


def aliases_for(cfg: dict, cli_typ: str) -> dict:
    """The aliases of one CLI type ({} if none)."""
    return dict((cfg or {}).get(str(cli_typ or '').upper(), {}) or {})


def check_alias(alias: str, commands: dict, hidden=()) -> str:
    """Conflict check against the commands of a CLI: {name: min_len}.
    Returns '' (ok) or the name of the command that wins over the alias: only a command with
    exactly this name (N99: an alias wins over an abbreviation). A hidden command (CONVERS, typed
    only from its priority length on) counts as a full name from that length: CONVE and CONVER are
    CONVERS, never an alias (KOORDINATION>CLI-69 B4, help conv.txt)."""
    alias = norm_alias(alias)
    if alias and alias in commands:
        return alias
    for name in hidden or ():
        n = commands.get(name) or len(name)
        if alias and len(alias) >= n and name.startswith(alias):
            return name
    return ''


def abbreviated_by(alias: str, commands: dict) -> list:
    """Commands of which the alias word is an abbreviation, sorted: the alias replaces that
    abbreviation (the warning of ALIAS +). [] for a full command name or no prefix."""
    alias = norm_alias(alias)
    if not alias or alias in commands:
        return []
    return sorted(name for name in commands if name.startswith(alias))


def expand(cfg: dict, cli_typ: str, word) -> str:
    """Expansion for an exact alias word of this CLI type, '' if none."""
    alias = norm_alias(word)
    if not alias:
        return ''
    return aliases_for(cfg, cli_typ).get(alias, '')


def set_alias(cfg: dict, cli_typ: str, alias, expansion) -> dict:
    """Copy of cfg with alias added/changed; raises ValueError on an invalid alias/expansion."""
    typ = str(cli_typ or '').upper()
    alias, text = norm_alias(alias), norm_expansion(expansion)
    if not _TYPE_RE.match(typ) or not alias:
        raise ValueError('invalid alias')
    if not text or text.split(' ', 1)[0].upper() == alias:
        raise ValueError('invalid command line')
    new = normalize_alias_cfg(cfg)
    new.setdefault(typ, {})[alias] = text
    return new


def del_alias(cfg: dict, cli_typ: str, alias) -> dict:
    """Copy of cfg without the alias (unchanged if it does not exist)."""
    typ, alias = str(cli_typ or '').upper(), norm_alias(alias)
    new = normalize_alias_cfg(cfg)
    if typ in new:
        new[typ].pop(alias, None)
        if not new[typ]:
            del new[typ]
    return new
