"""
TNN user commands of the node CLI (U1 gap list, KANN; sketch DEV-CLI/SKIZZE_TNN_BEFEHLE_U1.md):

    TIME                 date and time of the node, local and UTC
    TALK <call> <text>   one line to another user of this PoPT, by call (CH does it by channel)
    TALK <call>          talk mode: every line goes to the user until /Q (or Ctrl-Z), TALK_IDLE
                         seconds without input or the user leaving; his lines show up at once

TALK finds the user among the connections that have a CLI (not the own one, no BBS forward):
the exact call with SSID, or the call without SSID if exactly one connection has it. The line
is delivered through cli.offer_notice() (like CH): at once in the command state of the other user,
else before the next prompt, never in the middle of an input. In the talk mode (CLI state
TALK_STATE) lines from others are shown at once, without a prompt.
"""
import time
from datetime import datetime, timezone

from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase

TALK_MAX = 200          # characters of one TALK line
TALK_STATE = 11         # CLI state of the talk mode (free: 0-7, 10, 20, 21, 30, 50 are taken)
TALK_IDLE = 600         # seconds without own input: the talk mode ends
TALK_END = ('/Q', '/QUIT', '\x1a')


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

    def __init__(self, cli_main):
        super().__init__(cli_main)
        self._own_state_id = TALK_STATE
        self._talk_conn = None          # connection of the partner in talk mode
        self._talk_last = 0.0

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

    def _connections(self) -> list:
        try:
            return list(self._popt_handler.get_all_connections().values())
        except Exception:         # no connection list (e.g. during shutdown): nobody to reach
            return []

    def _send_to(self, target, text: str) -> bool:
        offer = getattr(getattr(target, 'cli', None), 'offer_notice', None)
        return callable(offer) and bool(offer(f'TALK {self._connection.to_call_str}: {text}'))

    def cmd_talk(self):
        words = self._words()
        if not words:
            return '\r # TALK <call> [text]\r'
        call, text = words[0].upper(), ' '.join(words[1:])
        if len(text) > TALK_MAX:
            return f'\r # Too long (max. {TALK_MAX} characters)\r'
        targets = find_talk_targets(self._connections(), self._connection, call)
        if not targets:
            return f'\r # {call} is not connected here\r'
        if len(targets) > 1:
            calls = ' '.join(sorted(getattr(c, 'to_call_str', '') for c in targets))
            return f'\r # {call} ambiguous: {calls}\r'
        target = targets[0]
        if not text:
            return self._talk_start(target)
        if not self._send_to(target, text):
            return f'\r # {target.to_call_str} can not get messages now\r'
        return f'\r # Sent to {target.to_call_str}\r'

    # ============================================================== talk mode
    def _talk_start(self, target) -> str:
        if not self._send_to(target, f'*** talks to you. Answer: TALK {self._connection.to_call_str} <text>'):
            return f'\r # {target.to_call_str} can not get messages now\r'
        self._talk_conn = target
        self._talk_last = time.monotonic()
        self._cliMain._StateManager.add_state(TALK_STATE, self.talk_state)
        self._cliMain.notice_states.add(TALK_STATE)
        self._cliMain.change_cli_state(TALK_STATE)
        return f'\r *** Talk with {target.to_call_str}. End with /Q\r'

    def _talk_end(self, why: str) -> str:
        partner = getattr(self._talk_conn, 'to_call_str', '')
        self._talk_conn = None
        if self._cliMain.state_index == TALK_STATE:
            self._cliMain.change_cli_state(1)
        return f'\r *** Talk with {partner} ended{why}\r' + self._get_ts_prompt()

    def talk_state(self):
        """ CLI state: every line goes to the partner """
        if not self._raw_input:
            return ''
        self._talk_last = time.monotonic()
        text = self._raw_input.decode(self._get_encoding()[0], 'ignore')
        for line in text.replace('\n', '\r').split('\r'):
            line = line.strip()
            if not line:
                continue
            if line.upper() in TALK_END or '\x1a' in line:
                return self._talk_end('')
            if self._talk_conn not in self._connections():
                return self._talk_end(': partner is gone')
            if not self._send_to(self._talk_conn, line[:TALK_MAX]):
                return self._talk_end(': partner can not get messages now')
        return ''

    def cron(self):
        """ Called by the CLI cron: the talk mode ends after TALK_IDLE seconds without input """
        if self._talk_conn is None or self._cliMain.state_index != TALK_STATE:
            self._talk_conn = None
            return
        if time.monotonic() - self._talk_last > TALK_IDLE:
            self._cliMain.send_output(self._talk_end(': no input'), env_vars=False)
