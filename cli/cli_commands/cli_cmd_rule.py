"""
Sysop command RULE (gap audit R42 B2/A19, KOORDINATION>CLI-72): fire an own automation rule with the
trigger 'cli' (automation/rule_api.RuleApi.fire_cli, DEV-Plan-Automation fd066152).

    RULE                  the switched-on own rules with a 'cli' trigger: command, name, radio or not
    RULE FIRE <command>   fire them; the engine runs them in its next tick, radio actions keep the send brake

Only after SYS (CLI_SYSOP_ONLY_CMDS, ACCESS_SYSOP, deny ALL). fire_cli checks the right once more with
cliMain.sysop_right (remote lock, fail closed). Rule texts are never shown, only id, name and command.
"""
import logging

from cfg.log_helpers import log_throttled
from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase

logger = logging.getLogger(__name__)
WIDTH = 79
LIST_MAX = 20


FIRE_REASON_KEYS = {code: f'cli_rule_rs_{code}' for code in ('no_right', 'bad_command', 'no_core', 'no_rule', 'busy')}


def _cut(text, width: int) -> str:
    text = ' '.join(str(text or '').split())
    return text if len(text) <= width else text[:max(0, width - 1)] + '~'


class CliCmdRule(CliModulBase):
    CLI_CMDS = (
        CliCmd('RULE', 4, 'cmd_rule', short='Automation rules with a CLI trigger (Sysop) [FIRE <command>]',
               area='sysop', access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    # ------------------------------------------------------------ helpers
    def _t(self, key: str, *values) -> str:
        text = self._getTabStr_CLI(key)
        return text.format(*values) if values else text

    def _msg(self, key: str, *values) -> str:
        return '\r # ' + _cut(self._t(key, *values), WIDTH - 3) + '\r'

    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).split()
        return words[:4]

    def _sysop_ok(self) -> bool:
        """ the one check for sysop things (remote lock, fail closed) """
        try:
            return self._cliMain.sysop_right() is True
        except Exception:
            return False

    def _api(self):
        """ RuleApi on the running core's automation manager; None if this build has none """
        try:
            from automation.rule_api import RuleApi
        except ImportError:
            return None
        handler = self._popt_handler
        get_manager = getattr(handler, 'get_automation', None)
        if not callable(get_manager):
            return None
        return RuleApi(get_manager=get_manager)

    def _audit(self, command: str, rules: list):
        """ SECURITY>CLI-28: RULE FIRE can send on the air - into the security audit like SCHED PAUSE;
            ids and command only, never texts; never raises """
        try:
            from core.security import get_security
            get_security().audit('automation', 'rule_fire', call=str(self._to_call_str or '').upper(),
                                 command=command.upper(), rules=','.join(rules))
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('cli_rule_audit', type(ex).__name__),
                          f'{self._logTag}RULE FIRE audit: {type(ex).__name__}')

    # ------------------------------------------------------------ command
    def cmd_rule(self):
        if not self._sysop_ok():
            return self._cliMain._unknown_cmd_text()
        api = self._api()
        if api is None:
            return self._msg('cli_rule_none')
        words = self._words()
        if not words:
            return self._list(api)
        if words[0].upper() == 'FIRE' and len(words) == 2:
            return self._fire(api, words[1])
        return self._msg('cli_rule_usage')

    def _cli_rules(self, api) -> list:
        """ [(command, id, name, radio)] of the switched-on own rules with a 'cli' trigger; an imported rule
            never fires from outside and is left out (RuleApi summary: enabled is False for it) """
        out = []
        for summary in api.list_rules():
            if summary.get('builtin') or not summary.get('enabled') or summary.get('trigger') != 'cli':
                continue
            rule = api.get_rule(summary.get('id')) or {}
            command = str((rule.get('trigger') or {}).get('command', '') or '').upper()
            out.append((command, summary.get('id', ''), summary.get('name', ''), bool(summary.get('radio'))))
        return out

    def _list(self, api) -> str:
        try:
            rules = self._cli_rules(api)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('cli_rule_list', type(ex).__name__),
                          f'{self._logTag}RULE list: {type(ex).__name__}')
            return self._msg('cli_rule_none')
        if not rules:
            return self._msg('cli_rule_empty')
        lines = [' # ' + self._t('cli_rule_head')]
        for command, rule_id, name, radio in rules[:LIST_MAX]:
            mark = ' ' + self._t('cli_rule_radio') if radio else ''
            lines.append(_cut(f'   {command:<12} {name or rule_id}{mark}', WIDTH))
        return '\r' + '\r'.join(lines) + '\r'

    def _fire(self, api, command: str) -> str:
        try:
            res = api.fire_cli(command, self._cliMain.sysop_right)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('cli_rule_fire', type(ex).__name__),
                          f'{self._logTag}RULE FIRE: {type(ex).__name__}')
            return self._msg('cli_rule_none')
        if res.get('ok'):
            self._audit(command, list(res.get('rules') or []))
            logger.info(f'{self._logTag}RULE FIRE {command.upper()} by {self._to_call_str}: '
                        f'{", ".join(res.get("rules") or [])}')
            return self._msg('cli_rule_fired', command.upper(), len(res.get('rules') or []))
        code = str(res.get('code') or '')
        if code in FIRE_REASON_KEYS:            # E13.50: the reason in the language of the CLI, not English
            return self._msg('cli_rule_refused', _cut(self._t(FIRE_REASON_KEYS[code]), 50))
        return self._msg('cli_rule_refused', _cut(res.get('reason', ''), 50))
