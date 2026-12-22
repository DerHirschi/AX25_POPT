"""ALIAS: command aliases of this CLI type and the own PoPT stations (user decision N18).

  ALIAS                      list (short: the outer radio link may be weak)
  ALIAS + <alias> <cmd line> sysop: add / change an alias of this CLI type
  ALIAS - <alias>            sysop: remove it
  ALIAS <alias> <cmd line>   sysop, TNN syntax (handbook 1.79mh05): like +
  ALIAS <alias>              sysop, TNN syntax: like - (a user gets the list)
"""
from cfg.constant import CLI_TYP_NO_CLI
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from cli import cli_alias
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase


class CliCmdAlias(CliModulBase):
    CLI_CMDS = (
        CliCmd('ALIAS', 2, 'cmd_alias', short='Command aliases / local stations', area='node', deny=('MCAST',)),
    )
    SYSOP_REQUIRED = '\r # Sysop login (SYS) required\r'

    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)

    def _words(self) -> list:
        enc = self._get_encoding()[0]
        out = []
        for word in self._parameter:
            if isinstance(word, bytes):
                word = word.decode(enc, 'ignore')
            word = str(word).replace('\r', '').strip()
            if word:
                out.append(word)
        return out

    def _is_sysop(self) -> bool:
        return bool(getattr(self._cliMain, 'is_sysop_login', False))     # SYS only (L13)

    def cmd_alias(self):
        words = self._words()
        if words and words[0] in ('+', '-'):
            if not self._is_sysop():
                return self.SYSOP_REQUIRED
            return self._change(words[0], words[1:])
        # TNN syntax without +/- (Audit T11): 'ALIAS <name> <command>' sets, 'ALIAS <name>' removes
        if len(words) > 1:
            if not self._is_sysop():
                return self.SYSOP_REQUIRED
            return self._change('+', words)
        if words and self._is_sysop():
            return self._change('-', words)
        return self._list()

    # ---- list ------------------------------------------------------------
    def _list(self) -> str:
        typ = self._cliMain.cli_name
        out = ''
        aliases = cli_alias.aliases_for(self._cliMain._alias_cfg(), typ)
        if aliases:
            out += f'\r Aliases {typ}:\r'
            for alias in sorted(aliases):
                out += f' {alias:<10} {aliases[alias]}\r'
        sysop = self._is_sysop()
        if not sysop and typ in getattr(self._cliMain, 'ALIAS_ONLY_LINK_TYPES', ()):
            # BBS: stations are no target by name, only the aliases above lead out
            return out or f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        # users see only reachable stations: switched on, not hidden, with a CLI
        stations = [st for st in self._cliMain._local_stations()
                    if sysop or (st.get('enabled', True) and not st.get('hidden')
                                 and str(st.get('cli', '') or '').upper() != CLI_TYP_NO_CLI)]
        if stations:
            out += '\r Local:\r'
            line = ''
            for st in stations:
                call, alias = str(st.get('call', '')), str(st.get('alias', '') or '')
                item = f'{alias}:{call}' if alias else call
                typ_txt = str(st.get('cli', '') or '')
                if typ_txt:
                    item += f'({typ_txt})'
                if st.get('hidden'):
                    item += '*'
                if not st.get('enabled', True):
                    item += '-'
                if line and len(line) + 1 + len(item) > 78:
                    out += f' {line}\r'
                    line = ''
                line = f'{line} {item}' if line else item
            if line:
                out += f' {line}\r'
        if not out:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        return out

    # ---- change (sysop) --------------------------------------------------
    @staticmethod
    def _save(setter, cfg: dict):
        """ Store the alias config and ask for a save (DEV-Config K2, never blocks): otherwise it
            reaches the file only with the next autosave. """
        setter(cfg)
        request_save = getattr(POPT_CFG, 'request_save', None)
        if callable(request_save):
            request_save()

    def _change(self, op: str, args: list) -> str:
        getter = getattr(POPT_CFG, 'get_cli_alias_cfg', None)
        setter = getattr(POPT_CFG, 'set_cli_alias_cfg', None)
        if not callable(getter) or not callable(setter):
            return '\r # Alias config not available\r'
        typ = self._cliMain.cli_name
        if not args or not cli_alias.norm_alias(args[0]):
            return '\r # ALIAS + <alias> <command> / ALIAS - <alias>\r'
        alias = cli_alias.norm_alias(args[0])
        try:
            cfg = cli_alias.normalize_alias_cfg(getter())
            if op == '-':
                if alias not in cli_alias.aliases_for(cfg, typ):
                    return f'\r # {alias}: no alias\r'
                self._save(setter, cli_alias.del_alias(cfg, typ, alias))
                return f'\r # {alias} removed\r'
            commands = {name: entry[0] for name, entry in self._cliMain._command_set.items()}
            winner = cli_alias.check_alias(alias, commands, self._cliMain.hidden_cmds())
            if winner:
                return f'\r # {alias}: command {winner} wins\r'
            try:
                new = cli_alias.set_alias(cfg, typ, alias, ' '.join(args[1:]))
            except ValueError:
                return '\r # ALIAS + <alias> <command> / ALIAS - <alias>\r'
            self._save(setter, new)
            out = f'\r # {alias} = {new[typ][alias]}\r'
            replaced = cli_alias.abbreviated_by(alias, commands)
            if replaced:            # N99: the exact word now runs the alias, not the command
                out += f" # Warning: {alias} no longer abbreviates {' '.join(replaced)}\r"
            return out
        except Exception as ex:
            logger.error(f'CLI ALIAS: config change failed: {ex!r}', exc_info=True)
            return '\r # Alias config not available\r'
