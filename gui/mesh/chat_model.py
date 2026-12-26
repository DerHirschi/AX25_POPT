"""
R63: Tk free model of the mesh chat window ('mesh_chat'), after the pattern of gui/portgroup/model.py. It reaches
the core only through the facade meshchat.* (core/mesh_chat_ui_port.py) over the window's client (get_ui_client():
query(), call(), subscribe()):

    window poll (Tk thread) ── meshchat.since(cursor) ──▶ entries (plain), cursor, gap
                            ── meshchat.send (command) ──▶ job_done.result (drained in the same poll)

No listener, no callback from another thread: the core keeps the entries in its ring, this model asks for the ones
after its cursor. A gap (the ring dropped entries the model did not read) becomes a GAP entry in the list.
Thread rule: Tk thread only. Messages are string tab keys; texts of users are shown, never logged.
"""
import logging
import time
from collections import deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from ax25.ax25_ports.mesh.mesh_chat_const import INBOX_MAX, SEND_EMPTY, SEND_FAILED, SEND_OK  # noqa: F401

SHOWN_MAX = 1000                # entries kept for the filter (the window shows at most as many lines)
SENDS_MAX = 16                  # sends waiting for their job_done
GAP = 'gap'                     # tag of the entry that marks a gap
# s a meshchat.ports answer is reused (R68, WARTESTELLEN_R67 #13): the window reads it three times while it opens
# (port box, state, destinations) and on every key of the text while no port is chosen (size) - over a network a
# round trip each; bridges and links change seldom, the poll shows a change within this long
PORTS_REUSE_S = 2.0


def _ask(fnc, name, default, **args):
    """ a query of the facade; default if the core refuses or does not answer (logged, throttled) """
    try:
        return fnc(name, **args)
    except Exception as ex:     # noqa: refused, timeout, closed client - the window shows what it has
        log_throttled(logger, logging.WARNING, ('mesh_chat_ui', name, type(ex).__name__),
                      f'Mesh chat: {name} failed: {type(ex).__name__}: {ex}')
        return default


class MeshChatModel:
    def __init__(self, ui, clock=time.monotonic):
        self._ui = ui
        self._clock = clock
        self._ports = (None, [])    # (time read, rows) of the last meshchat.ports (PORTS_REUSE_S)
        self._entries = deque(maxlen=SHOWN_MAX)
        self._new = []
        self._cursor = 0
        self._sends = {}            # job id -> True; results in self._results
        self._results = []
        self._sub = None
        self.port_id = None         # None: all mesh ports
        self.direct_only = False

    # ------------------------------------------------------------------ life cycle
    def attach(self) -> list:
        """ subscribe to this client's job_done, read what the core has; the history (filtered) """
        if self._ui is not None and self._sub is None:
            try:
                self._sub = self._ui.subscribe(self._on_event, kinds={'job_done'})
            except Exception as ex:     # noqa: without a bus sending still works, its result is not shown
                logger.warning(f'Mesh chat: no job_done subscription: {ex}')
        self._read()
        self._new = []
        return self.history()

    def detach(self):
        if self._sub is not None and self._ui is not None:
            try:
                self._ui.unsubscribe(self._sub)
            except Exception as ex:     # noqa: the client is gone with the core
                logger.warning(f'Mesh chat: unsubscribe failed: {ex}')
        self._sub = None
        self._sends.clear()
        self._entries.clear()
        self._new = []

    # ------------------------------------------------------------------ data
    def _read(self):
        if self._ui is None:
            return
        for _round in range(INBOX_MAX // 100 + 1):
            answer = _ask(self._ui.query, 'meshchat.since', None, cursor=self._cursor)
            if not answer:
                return
            if answer.get('gap'):
                self._add({'gap': True, 'time': time.time()})
            for entry in answer.get('entries') or ():
                self._add(dict(entry))
            self._cursor = int(answer.get('cursor', self._cursor))
            if not answer.get('more'):
                return

    def _add(self, entry: dict):
        self._entries.append(entry)
        self._new.append(entry)
        del self._new[:-SHOWN_MAX]

    def take_new(self) -> list:
        """ new entries since the last call that pass the filter """
        self._read()
        new, self._new = self._new, []
        return [entry for entry in new if self.wanted(entry)]

    def history(self, limit: int = 0) -> list:
        entries = [entry for entry in self._entries if self.wanted(entry)]
        return entries[-limit:] if limit else entries

    def wanted(self, entry: dict) -> bool:
        if entry.get('gap'):
            return True
        if self.port_id is not None and entry.get('port_id') != self.port_id:
            return False
        return not (self.direct_only and not entry.get('direct'))

    # ------------------------------------------------------------------ ports
    def ports(self) -> list:
        """ [(port_id, name, connected, bridge_on)] of all mesh ports """
        now = self._clock()
        at, kept = self._ports
        if at is not None and 0.0 <= now - at < PORTS_REUSE_S:
            return list(kept)
        rows = _ask(self._ui.query, 'meshchat.ports', []) if self._ui is not None else []
        rows = [(int(r[0]), str(r[1]), bool(r[2]), bool(r[3])) for r in rows or ()]
        self._ports = (now, rows)
        return list(rows)

    def dest_calls(self, port_id) -> list:
        if self._ui is None or port_id is None:
            return []
        return list(_ask(self._ui.query, 'meshchat.dest_calls', [], port_id=int(port_id)) or [])

    def chunk_info(self, port_id, text: str) -> tuple:
        if self._ui is None or port_id is None:
            return 0, 0, 0
        info = _ask(self._ui.query, 'meshchat.chunk_info', None, port_id=int(port_id), text=str(text or ''))
        return tuple(info) if info else (0, 0, 0)

    # ------------------------------------------------------------------ format
    @staticmethod
    def format_entry(entry: dict, own: str = '') -> tuple:
        """ (time 'HH:MM', who, marker, text, tag) - tag: rx | tx | direct | gap """
        stamp = time.strftime('%H:%M', time.localtime(entry.get('time', time.time())))
        if entry.get('gap'):
            return stamp, '', '', '', GAP
        if entry.get('dir') == 'tx':
            dest = entry.get('peer', '')
            return stamp, own or '>>', (f'> {dest}' if dest else '>'), entry.get('text', ''), 'tx'
        direct = bool(entry.get('direct'))
        return stamp, entry.get('peer', ''), ('*' if direct else ':'), entry.get('text', ''), \
            ('direct' if direct else 'rx')

    def format_line(self, entry: dict, own: str = '', gap_text: str = '...') -> str:
        stamp, who, marker, text, tag = self.format_entry(entry, own)
        if tag == GAP:
            return f'{stamp} {gap_text}'
        port = f"P{entry.get('port_id')} " if self.port_id is None else ''
        return f'{stamp} {port}{who} {marker} {text}'

    # ------------------------------------------------------------------ send
    def send(self, port_id, text: str, dest_call: str = '') -> str:
        """ queue the send; '' when queued (the result comes with take_results), else a SEND_* key now """
        text = str(text or '').strip()
        if not text:
            return SEND_EMPTY
        if self._ui is None or port_id is None:
            return SEND_FAILED
        try:
            job = self._ui.call('meshchat.send', port_id=int(port_id), text=text, dest_call=str(dest_call or ''))
        except Exception as ex:     # noqa: refused (rate of the client, queue full): shown as failed
            logger.warning(f'Mesh chat: send on port {port_id} refused: {ex}')
            return SEND_FAILED
        if not job:
            return SEND_FAILED
        while len(self._sends) >= SENDS_MAX:
            self._sends.pop(next(iter(self._sends)))
        self._sends[job] = True
        return ''

    def _on_event(self, kind: str, fields: dict):
        # Tk thread: the subscription is drained in take_results()
        if kind != 'job_done' or self._sends.pop(fields.get('id'), None) is None:
            return
        result = fields.get('result') if fields.get('ok') else None
        self._results.append(str(result) if result else SEND_FAILED)

    def take_results(self) -> list:
        """ SEND_* keys of the sends whose job_done came since the last call """
        if self._sub is not None:
            try:
                self._sub.drain()
            except Exception as ex:     # noqa
                logger.warning(f'Mesh chat: drain failed: {ex}')
        out, self._results = self._results, []
        return out
