"""Test helpers: build every CLI type (NODE, SYSOP, BOX, MCAST, CONV) without a running PoPT.

Used by tests/test_cli_help_*.py. The connection, port handler, BBS and rights manager are mocks;
rights are given as a plain list of allowed command names.
"""
import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli.cli_frontends.cliNODE import NodeCLI
from cli.cli_frontends.cliSYSOP import UserCLI
from cli.cli_frontends.cliBOX import BoxCLI
from cli.cli_frontends.cliMCAST import MCastCLI
from cli.cli_frontends.cliConv import ConverseCLI
from cli.cli_const import (CLI_DEF_CMD_NODE, CLI_DEF_CMD_SYSOP, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST,
                           CLI_DEF_CMD_CONV, CLI_DEF_CMD_ALL)

LANG_EN = 1

# CLI type -> (class, base right list of rights_manager._get_base_cli_commands)
CLI_TYPES = {
    'NODE':  (NodeCLI,     CLI_DEF_CMD_NODE),
    'SYSOP': (UserCLI,     CLI_DEF_CMD_SYSOP),
    'BOX':   (BoxCLI,      CLI_DEF_CMD_BOX),
    'MCAST': (MCastCLI,    CLI_DEF_CMD_MCAST),
    'CONV':  (ConverseCLI, CLI_DEF_CMD_CONV),
}


def allowed_full(typ):
    """Right 'all': every command of the base list of this CLI type."""
    return list(CLI_TYPES[typ][1])


def allowed_basic(typ):
    """Default level 'basic' without SYS login: CLI_DEF_CMD_ALL (no SEC) within the base list."""
    return [cmd for cmd in CLI_TYPES[typ][1] if cmd in CLI_DEF_CMD_ALL]


def make_cli(typ, allowed=None, lang=LANG_EN, sysop=False, call='MD1USR'):
    """Returns (cli, sent): sent collects the bytes given to connection.send_data."""
    cls = CLI_TYPES[typ][0]
    conn = MagicMock()
    conn.get_stat_cfg = {'stat_parm_Call': 'MD1NODE'}
    conn.my_call_str = 'MD1NODE'
    conn.to_call_str = call
    conn.port_id = 0
    conn.is_link = False
    conn.bbs_connection = False
    conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=lang,
                                       cli_sidestop=0, sys_pw='', sys_pw_parm=[], TYP='', Name='x',
                                       bbs_newUser=False)
    handler = conn.own_port.popt_handler
    handler.get_routing_engine.return_value = None
    handler.get_bbs.return_value.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST'}
    sent = []
    conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
    with patch('cli.cli_main.cliMain.DefaultCLI.load_fm_file', return_value=''):
        c = cls(conn)
    c._BaycomAuth_srv._is_auth = sysop
    c._encoding = ('UTF-8', 'ignore')
    c.rights_manager = MagicMock()
    c.rights_manager.get_allowed_cli_commands.return_value = list(allowed_full(typ) if allowed is None
                                                                  else allowed)
    c.rights_manager.is_cli_right.return_value = False
    # E12.08: the fake SYS user is the station sysop (level admin); below it a function right counts as named
    c.rights_manager.sys_login_sysop.return_value = sysop
    c.rights_manager.cli_right_named.side_effect = lambda *a, **k: c.rights_manager.is_cli_right(*a, **k)
    sent.clear()
    return c, sent


def resolve(c, text):
    """Which command does the real DefaultCLI._find_cmd() pick for `text`?
    Returns the command name, or the error text (unknown / ambiguous)."""
    if not getattr(c, '_resolve_patched', False):
        c._command_set = {k: (v[0], (lambda name: (lambda: name))(k), v[2], v[3])
                          for k, v in c._command_set.items()}
        c._resolve_patched = True
    c._cmd = text.encode()
    return c._find_cmd()
