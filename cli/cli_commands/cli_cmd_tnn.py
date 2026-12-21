"""
TNN user commands of the node CLI (U1 gap list, KANN; sketch DEV-CLI/SKIZZE_TNN_BEFEHLE_U1.md):

    TIME                 date and time of the node, local and UTC
    TALK <call> <text>   one line to another user of this PoPT, by call (CH does it by channel)

TALK finds the user among the connections that have a CLI (not the own one, no BBS forward):
the exact call with SSID, or the call without SSID if exactly one connection has it. The line
is delivered through cli.offer_notice() (like CH): at once in the command state of the other user,
else before the next prompt, never in the middle of an input. The talk mode of TNN (TALK <call>
without text) is not built yet.
"""
from datetime import datetime, timezone

from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase

TALK_MAX = 200          # characters of one TALK line


def _base(call: str) -> str:
    return str(call or '').strip().upper().split('-')[0]


def _full(call: str) -> str:
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def find_talk_targets(connections, own_conn, call: str) -> list:
    """ Connections that TALK <call> means: exact call (with SSID) first, else all with that call
        without SSID. Only connections with a CLI, never the own one and no BBS forward. """
    wanted = _full(call)
    users = [c for c in connections
             if c is not own_conn and getattr(c, 'cli', None) is not None
             and not getattr(c, 'bbs_connection', False)]
    exact = [c for c in users if _full(getattr(c, 'to_call_str', '')) == wanted]
    if exact or '-' in wanted:
        return exact
    return [c for c in users if _base(getattr(c, 'to_call_str', '')) == wanted]


class CliCmdTnn(CliModulBase):
    CLI_CMDS = (
        CliCmd('TIME', 2, 'cmd_time', short='Date and time of this node', area='node', log_args='none'),
        CliCmd('TALK', 2, 'cmd_talk', short='Send one line to another user of this node', area='node',
               log_args='none'),
    )

    def _words(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').split()
        return words

    @staticmethod
    def time_line(now: datetime = None) -> str:
        now = (now or datetime.now(timezone.utc)).astimezone()
        utc = now.astimezone(timezone.utc)
        zone = now.tzname() or ''
        return (f"{now.strftime('%Y-%m-%d %H:%M:%S')} {zone}".rstrip()
                + f"  ({utc.strftime('%H:%M:%S')} UTC)")

    def cmd_time(self):
        return f'\r # {self.time_line()}\r'

    def cmd_talk(self):
        words = self._words()
        if len(words) < 2:
            return '\r # TALK <call> <text>\r'
        call, text = words[0].upper(), ' '.join(words[1:])
        if len(text) > TALK_MAX:
            return f'\r # Too long (max. {TALK_MAX} characters)\r'
        try:
            connections = list(self._popt_handler.get_all_connections().values())
        except Exception:         # no connection list (e.g. during shutdown): nobody to reach
            connections = []
        targets = find_talk_targets(connections, self._connection, call)
        if not targets:
            return f'\r # {call} is not connected here\r'
        if len(targets) > 1:
            calls = ' '.join(sorted(getattr(c, 'to_call_str', '') for c in targets))
            return f'\r # {call} ambiguous: {calls}\r'
        target = targets[0]
        offer = getattr(target.cli, 'offer_notice', None)
        if not callable(offer) or not offer(f'TALK {self._connection.to_call_str}: {text}'):
            return f'\r # {target.to_call_str} can not get messages now\r'
        return f'\r # Sent to {target.to_call_str}\r'
