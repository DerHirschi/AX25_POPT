"""
Helpers of tests/test_rights_cli_inventory_r72.py: the rights class of every CLI command name (R72, Fehlersuche
Rechte 1/2). A command put into a CLI_DEF_CMD_* table lands in CLI_DEF_CMD_ALL, so the default level 'basic' gets
it without login, unless it is a security command or in CLI_SYSOP_ONLY_CMDS: the ratchet makes that choice
visible. Regenerate the snapshot (tests/rights_cli_inventory.py) only after a post of DEV-Security or DEV-Rechte
that names the new or changed commands and their class (its id in the commit message), never to make a red run
green:

    PYTHONPATH=.:tests python3 tests/rights_cli_inventory_lib.py > tests/rights_cli_inventory.py   (in a copy)

Class: way + flags + ' ' + CLI types
    way     sec (SYS login or security_sysop), sysop:SYS (only the SYS login), sysop:<right> (SYS login or the
            function right), basic (every level from 'basic' up without login), none (in no table of a level)
    flags   +guest (level guest = unknown stations), +tguest (anonymous telnet guest), +min (level minimal)
    types   the CLI types whose command table (cli.command_set, tests/cli_fake.make_cli) has it
"""
import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
from cli.cli_const import (CLI_DEF_CMD_ALL, CLI_DEF_CMD_BOX, CLI_DEF_CMD_CONV, CLI_DEF_CMD_MCAST,
                           CLI_DEF_CMD_NODE, CLI_DEF_CMD_SYSOP, CLI_GUEST_CMDS, CLI_MINIMAL_CMDS, CLI_SECURITY_CMDS,
                           CLI_SYSOP_ONLY_CMDS, CLI_TELNET_GUEST_CMDS)

TABLES = (('NODE', CLI_DEF_CMD_NODE), ('SYSOP', CLI_DEF_CMD_SYSOP), ('BOX', CLI_DEF_CMD_BOX),
          ('MCAST', CLI_DEF_CMD_MCAST), ('CONV', CLI_DEF_CMD_CONV))
_SETS = {}


def command_sets() -> dict:
    """ {type: set of the names of the real command table} (cached) """
    if not _SETS:
        from cli_fake import CLI_TYPES, make_cli
        for typ in CLI_TYPES:
            cli_obj, _sent = make_cli(typ, sysop=True)
            _SETS[typ] = set(cli_obj.command_set)
    return _SETS


def classify(name: str) -> str:
    if name in CLI_SECURITY_CMDS:
        way = 'sec'
    elif name in CLI_SYSOP_ONLY_CMDS:
        way = f'sysop:{CLI_SYSOP_ONLY_CMDS[name] or "SYS"}'
    elif name in CLI_DEF_CMD_ALL:
        way = 'basic'
    else:
        way = 'none'
    for flag, table in (('+guest', CLI_GUEST_CMDS), ('+tguest', CLI_TELNET_GUEST_CMDS), ('+min', CLI_MINIMAL_CMDS)):
        if name in table:
            way += flag
    types = ','.join(typ for typ, cmds in sorted(command_sets().items()) if name in cmds)
    return f'{way} {types}'.strip()


def names() -> set:
    out = set()
    for _typ, table in TABLES:
        out.update(table)
    for cmds in command_sets().values():
        out.update(cmds)
    out.update(CLI_SYSOP_ONLY_CMDS, CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS)
    return out


def current() -> dict:
    return {name: classify(name) for name in names()}


def render(inventory: dict) -> str:
    lines = ['"""',
             'Snapshot of the rights class of every CLI command (R72, Fehlersuche Rechte), see',
             'tests/rights_cli_inventory_lib.py. Generated, never edited by hand.',
             'WHO MAY REGENERATE IT: only after a post of DEV-Security or DEV-Rechte that names the changed commands',
             'and their class (the finding or review id goes into the commit message). A red run is no reason to',
             'regenerate it - it is the question "which level may run this command?".',
             '"""',
             'INVENTORY = {']
    lines += [f'    {name!r}: {inventory[name]!r},' for name in sorted(inventory)]
    lines.append('}')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    print(render(current()), end='')
