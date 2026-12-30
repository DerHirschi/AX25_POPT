"""
Station text variants by hand (PRIO 52, DEV-CLI/SKIZZE_STATIONSTEXTE_P52.md), node CLI, sysop:

    TEXT                 which variant each text kind uses now on this port, and why
    TEXT VAR <name>      switch to a variant until TEXT VAR AUTO or a restart
    TEXT VAR AUTO        back to schedule and port

SYS login or the right 'station_text' (sysop_right, R6; ex works nobody has it). The variant must be
one of the station's variants (settings); with none configured, any valid name. Only the choice of
the file changes: the texts themselves are edited in the settings (later the station window).
"""
from cli import station_texts
from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG

RIGHT_STATION_TEXT = 'station_text'
_KIND_NAMES = {'ctx': 'C-text', 'btx': 'Bye', 'itx': 'Info', 'litx': 'Long info', 'atx': 'News'}


class CliCmdText(CliModulBase):
    # in no right level: DefaultCLI.get_allowed_cmds() adds it for SYS or the right (CLI_SYSOP_ONLY_CMDS)
    CLI_CMDS = (
        CliCmd('TEXT', 4, 'cmd_text', short='Station text variants (Sysop) [VAR <name>|AUTO]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', '').split()
        return words

    def _station(self) -> str:
        return str(getattr(self._cliMain, '_stat_cfg_index_call', '') or '')

    def _cfg(self) -> dict:
        get = getattr(POPT_CFG, 'get_station_text_cfg', None)
        return get(self._station()) if callable(get) else {}

    def cmd_text(self):
        if not self._cliMain.sysop_right(RIGHT_STATION_TEXT):
            return '\r # Sysop login (SYS) required\r'
        words = self._args()
        if not words:
            return self._status()
        if words[0].upper() != 'VAR' or len(words) != 2:
            return '\r # TEXT [VAR <name>|AUTO]\r'
        call = self._station()
        name = words[1]
        if name.upper() == 'AUTO':
            station_texts.set_active_variant(call, '', origin='cli')
            logger.info(f'CLI: station text variant of {call} back to auto by {self._to_call_str}')
            return '\r # Text variant: auto (schedule and port)\r'
        name = name.lower()
        known = self._cfg().get('variants')
        if not station_texts.valid_variant(name) or (known is not None and name not in known):
            return '\r # Unknown variant' + (f" ({', '.join(known)})" if known else '') + '\r'
        station_texts.set_active_variant(call, name, origin='cli')
        logger.info(f'CLI: station text variant of {call} set to {name} by {self._to_call_str}')
        return f'\r # Text variant: {name} (until TEXT VAR AUTO or a restart)\r'

    def _status(self) -> str:
        cfg = self._cfg()
        call = self._station()
        port_id = getattr(getattr(self._connection, 'own_port', None), 'port_id', None)
        lines = [f'Station {call}, port {port_id}',
                 'Variants: ' + (', '.join(cfg.get('variants', [])) or '-'),
                 'Active: ' + (station_texts.get_active_variant(call) or 'auto')]
        if cfg.get('port_mode') == 'append':
            lines.append('Port text: appended')
        for kind in station_texts.TEXT_KINDS:
            lines.append(f'  {_KIND_NAMES[kind]:<10} {station_texts.choice(cfg, call, kind, port_id)}')
        return '\r' + '\r'.join(' ' + ln for ln in lines) + '\r'
