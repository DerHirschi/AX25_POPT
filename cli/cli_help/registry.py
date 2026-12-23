"""
CLI command registry: one description (CliCmd) per command.

A command module declares its commands as a class constant

    CLI_CMDS = (
        CliCmd('MH', 0, 'cmd_mh', short='MYHeard List', area='mh'),
        ...
    )

and the CLI frontend registers them with DefaultCLI._register(module, module.CLI_CMDS). That fills
the old command table DefaultCLI._command_set (name -> (min_len, function, help_str, str_vars)),
which stays the interface for _find_cmd, tests and frontends, plus DefaultCLI.cmd_meta (name -> CliCmd)
for the help system.

Names, priority short forms (min_len) and rights are NOT changed by the registry: rights still come
from the CLI_DEF_CMD_* lists (cli/cli_const.py) and the right levels. The lists follow from the
declarations: a command is in the default list of every CLI type that registers it, except the types
named in 'deny'. tests/cli_gen.py adds missing names to the lists, tests/test_cli_rights_lists.py checks it.
"""
from dataclasses import dataclass

# Help groups (HELP list / HELP INDEX), in display order
AREAS = ('general', 'node', 'mh', 'stat', 'info', 'user', 'aprs', 'cli', 'game', 'routing', 'ip',
         'bbs', 'mcast', 'conv', 'sysop')

# Access shown on the help page; the real check stays with the rights / the command itself
ACCESS_RIGHTS = ''          # by right level / user rights (CLI_DEF_CMD_* lists)
ACCESS_SYSOP  = 'sys'       # needs the SYS login or a sysop right (e.g. TNLOG, SEC, routing changes)

# CliCmd.deny: CLI types (cli_name, cfg/constant.py CLI_TYP_*) whose default right list leaves the
# command out. 'USER' is the sysop terminal (CLI_TYP_SYSOP). DENY_ALL = in no default list.
DENY_ALL = '*'

_KEY_CHARS = 'abcdefghijklmnopqrstuvwxyz0123456789_'
_KEY_MAP = {'!': '_excl', '<': '_from', '>': '_to', '@': '_at', '?': 'shelp'}


def default_help_key(name: str) -> str:
    """ File name (without .txt) for a command name: lower case [a-z0-9_] only.
        'C!' -> 'c_excl', 'L<' -> 'l_from', 'L>' -> 'l_to', 'L@' -> 'l_at', '?' -> 'shelp' """
    out = ''
    for ch in name.lower():
        if ch in _KEY_CHARS:
            out += ch
        else:
            out += _KEY_MAP.get(ch, '_')
    return out


@dataclass(frozen=True)
class CliCmd:
    name: str                   # command name, unchanged, key in the right lists
    min_len: int                # priority short form as before (0 = none); shorter unique prefixes work too
    handler: str                # method name on the module that declares the command
    short: str = ''             # English one-liner (fallback; old table field 2)
    short_key: str = ''         # string table key of the old one-liner (cfg/string_tab.py), if any
    help_key: str = ''          # help file name without .txt; '' = default_help_key(name)
    area: str = 'general'       # group in HELP / HELP INDEX (AREAS)
    str_vars: bool = False      # StringVARS allowed in the output (old table field 3)
    access: str = ACCESS_RIGHTS  # shown on the help page: '' or ACCESS_SYSOP
    subs: tuple = ()            # sub topics in the help file (@sub NAME)
    hidden: bool = False        # executable and documented, but not listed by ? / HELP
    log_args: str = ''          # command log (cli/cli_cmd_log.py): '' = full, 'mask' = hosts masked, 'none' = length only
    deny: tuple = ()            # CLI types (cli_name) without this command in the default right list; ('*',) = none
    level: str = ''             # stored right levels (CLI_RIGHTS_MIGRATION via tests/cli_gen.py): '' = no_login,
                                # 'login' = with_login (also needs the with_login default, see SEC),
                                # 'sysop' = in no default list at all (like deny=('*',))

    @property
    def key(self) -> str:
        return self.help_key or default_help_key(self.name)

    def in_default_list(self, cli_name: str) -> bool:
        """ True if the command belongs in the default right list CLI_DEF_CMD_<type> of this CLI type. """
        return self.level != 'sysop' and DENY_ALL not in self.deny and cli_name not in self.deny


def resolve_cmd(inp: str, cmds, min_len, hidden=None) -> list:
    """ Abbreviation matching of DefaultCLI._find_cmd:
        cmds     allowed command names in table order
        min_len  function name -> priority short form (0 = none)
        hidden   optional name -> bool (CliCmd.hidden)
        A command whose priority short form equals the input wins at once; otherwise every
        command that starts with the input is a hit. Of several hits, the one whose priority short
        form starts the input wins if it is the only such hit (TNN: PO = PORT, CO = CONNECT,
        DE = DEST, RO = ROUTES; TNN check 2026-12-22). Returns the hits (1 = unique).
        A hidden command (e.g. CONVERS, sent by TNN on link setup) takes part only from its
        priority length on (whole name if 0) and only if no listed command matches: it never
        makes a listed command ambiguous and never shows up in an ambiguity list. """
    hits, hidden_hits = [], []
    for cmd in cmds:
        n = min_len(cmd)
        if hidden is not None and hidden(cmd):
            if len(inp) >= (n or len(cmd)) and inp == cmd[:len(inp)]:
                hidden_hits.append(cmd)
            continue
        if n and inp == cmd[:n]:
            return [cmd]
        if inp == cmd[:len(inp)]:
            hits.append(cmd)
    if len(hits) > 1:
        preferred = [cmd for cmd in hits if min_len(cmd) and inp.startswith(cmd[:min_len(cmd)])]
        if len(preferred) == 1:
            return preferred
    return hits or hidden_hits
