"""CLI package.

The frontend classes and ``CLI_OPT`` are loaded on first access (PEP 562,
Python >= 3.7).  Importing a submodule such as ``cli.cli_const`` (done by
``cfg.default_config`` while ``POPT_CFG`` is being built) therefore no longer
pulls in ``cliMain`` -> ``UserDB.rights_manager`` -> ``cfg.popt_config``,
which ran into a circular import.  ``from cli import CLI_OPT, NoneCLI`` keeps
working unchanged.
"""
import importlib

_FRONTENDS = {
    'NoneCLI':  'cli.cli_frontends.cliNONE',
    'NodeCLI':  'cli.cli_frontends.cliNODE',
    'UserCLI':  'cli.cli_frontends.cliSYSOP',
    'MCastCLI': 'cli.cli_frontends.cliMCAST',
    'BoxCLI':   'cli.cli_frontends.cliBOX',
    'ConverseStationCLI': 'cli.cli_frontends.cliConv',     # station type CONV (PRIO 55, DEV-Converse)
}

__all__ = ['CLI_OPT', 'NoneCLI', 'NodeCLI', 'UserCLI', 'MCastCLI', 'BoxCLI', 'ConverseStationCLI']


def _build_cli_opt():
    from cfg.constant import CLI_TYP_PIPE
    none_cli = __getattr__('NoneCLI')
    user_cli = __getattr__('UserCLI')
    node_cli = __getattr__('NodeCLI')
    mcast_cli = __getattr__('MCastCLI')
    box_cli = __getattr__('BoxCLI')
    conv_cli = __getattr__('ConverseStationCLI')
    return {
        user_cli.cli_name:  user_cli,
        node_cli.cli_name:  node_cli,
        none_cli.cli_name:  none_cli,
        CLI_TYP_PIPE:       none_cli,
        mcast_cli.cli_name: mcast_cli,
        box_cli.cli_name:   box_cli,
        conv_cli.cli_name:  conv_cli,
    }


def __getattr__(name):
    if name in _FRONTENDS:
        value = getattr(importlib.import_module(_FRONTENDS[name]), name)
    elif name == 'CLI_OPT':
        value = _build_cli_opt()
    else:
        raise AttributeError("module {!r} has no attribute {!r}".format(__name__, name))
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
