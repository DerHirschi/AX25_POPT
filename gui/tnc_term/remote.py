"""
TNC terminal window (R62b), Tk free: the targets of the model through the facade tncterm.* (core/tnc_term_ui_port.py).

RemoteTargets(ui) is the model's target source; ui is the window's client of the core (get_ui_client(): query(),
call()). A RemoteTarget has the interface of the core's TermTarget, each method one query or command; the
session token is chosen here (secrets), the core binds it to this client. Commands are queued: attach and
detach answer at once, the result (open, refused with its reason, lending, closed) comes with the next read.
Every read, tap read and send is a sign of life for the core's lease (it ends a session left alone for 10 s).
Thread rule: GUI thread only (the model's poll every 50 ms). Messages are (string tab key, args).
"""
import logging
import secrets

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SEND_MAX = 1024                 # characters per send command (as the core's tnc_term_ui_port.SEND_MAX)
ENCODING = 'latin-1'


def _msg(value) -> tuple:
    """ [key, [args]] -> (key, tuple(args)); [] / None -> () """
    if not value:
        return ()
    key, args = value[0], value[1] if len(value) > 1 else ()
    return str(key), tuple(args or ())


def _ask(fnc, name, default, **args):
    """ a query or command of the facade; default if the core refuses or does not answer (logged, throttled) """
    try:
        return fnc(name, **args)
    except Exception as ex:     # noqa: refused, timeout, closed client - the window shows what it has
        log_throttled(logger, logging.WARNING, ('tnc_term_ui', name, type(ex).__name__),
                      f'TNC terminal: {name} failed: {type(ex).__name__}: {ex}')
        return default


class RemoteTargets:
    """ target source of TermModel: tncterm.targets of the core """
    def __init__(self, ui):
        self._ui = ui

    def targets(self) -> dict:
        if self._ui is None:
            return {}
        rows = _ask(self._ui.query, 'tncterm.targets', {}) or {}
        return {int(pid): RemoteTarget(self._ui, int(pid), row) for pid, row in sorted(rows.items())}


class RemoteTap:
    """ the model's tap: take() -> [(direction, bytes)], dropped, stopped """
    def __init__(self, target):
        self._target = target
        self._since = 0
        self.dropped = 0
        self.stopped = False

    def take(self) -> list:
        answer = _ask(self._target._ui.query, 'tncterm.tap_read', None, token=self._target.token,
                      since=self._since)
        if not answer:
            return []
        self._since = int(answer.get('seq', self._since))
        self.dropped = int(answer.get('dropped', 0) or 0)
        self._target._mode = str(answer.get('mode', '') or '')
        if answer.get('state') in ('closed', 'refused', 'ended', 'gone'):
            self.stopped = True
        return [(str(d), str(t).encode(ENCODING, 'replace')) for d, t in answer.get('chunks') or []]


class RemoteTarget:
    def __init__(self, ui, port_id: int, row: dict):
        self._ui = ui
        self.port_id = port_id
        self.kind = str(row.get('kind', ''))
        self.exclusive = bool(row.get('exclusive'))
        self.supports_tap = bool(row.get('tap'))
        label = row.get('label', '')
        self.label = label if isinstance(label, str) else _msg(label)
        self._occupant = str(row.get('occupant', '') or '')
        self._mycalls = [str(c) for c in row.get('mycalls') or ()]
        self.token = secrets.token_hex(16)
        self._since = 0
        self._state = ''                # '' (not attached), attaching, open, refused, closed, ended, gone
        self._closed = ()
        self._pending = ()
        self._mode, self._channel, self._channels = '', 0, 0
        self._returned = None

    def confirm_text(self) -> tuple:
        return _msg(_ask(self._ui.query, 'tncterm.confirm', [], port_id=self.port_id))

    def occupant(self) -> str:
        return self._occupant

    def mycalls(self) -> list:
        return list(self._mycalls)

    # -- connection
    def attach(self) -> tuple:
        try:
            self._ui.call('tncterm.attach', port_id=self.port_id, token=self.token)
        except Exception as ex:     # noqa: refused before it ran (role, closed client): the window says why
            logger.warning(f'TNC terminal: attach port {self.port_id} refused: {ex}')
            return 't2e_term_stopped', (self.port_id,)
        self._state = 'attaching'
        return ()

    def detach(self):
        if self._state:
            _ask(self._ui.call, 'tncterm.detach', None, token=self.token)

    @property
    def closed(self) -> bool:
        return self._state in ('refused', 'closed', 'ended', 'gone')

    def closed_message(self) -> tuple:
        return self._closed or ('t2e_term_closed', (self.port_id,))

    def pending(self) -> tuple:
        if self._state == 'attaching' and self.exclusive:
            return 't2e_term_lending', (self.port_id,)
        return self._pending

    def return_message(self):
        """ None while the core gives the port back, () when it runs again, else the message """
        if self._returned is not None:
            return self._returned
        answer = _ask(self._ui.query, 'tncterm.read', None, token=self.token, since=self._since)
        if not answer or answer.get('state') == 'gone':
            self._returned = ()
            return self._returned
        returned = answer.get('returned')
        if returned is not None:
            self._returned = _msg(returned)
        return self._returned

    # -- data
    def send(self, data: bytes) -> bool:
        text = bytes(data).decode(ENCODING)
        for start in range(0, len(text), SEND_MAX):
            try:
                self._ui.call('tncterm.send', token=self.token, data=text[start:start + SEND_MAX])
            except Exception as ex:     # noqa: queue full or refused: the model shows 'full'
                logger.warning(f'TNC terminal: send to port {self.port_id} refused: {ex}')
                return False
        return True

    def take(self) -> bytes:
        answer = _ask(self._ui.query, 'tncterm.read', None, token=self.token, since=self._since)
        if not answer:
            return b''
        self._since = int(answer.get('seq', self._since))
        self._state = str(answer.get('state', ''))
        self._closed = _msg(answer.get('closed'))
        self._pending = _msg(answer.get('pending'))
        self._mode = str(answer.get('mode', '') or '')
        self._channel = int(answer.get('channel', 0) or 0)
        self._channels = int(answer.get('channels', 0) or 0)
        return str(answer.get('data', '') or '').encode(ENCODING, 'replace')

    # -- state shown in the window
    def mode(self) -> str:
        return self._mode

    def channel(self) -> int:
        return self._channel

    def channel_count(self) -> int:
        return self._channels

    # -- host mode tap
    def start_tap(self):
        try:
            self._ui.call('tncterm.tap_start', port_id=self.port_id, token=self.token)
        except Exception as ex:     # noqa: refused before it ran
            logger.warning(f'TNC terminal: tap on port {self.port_id} refused: {ex}')
            return None
        self._state = 'attaching'
        return RemoteTap(self)

    def stop_tap(self, tap):
        _ask(self._ui.call, 'tncterm.tap_stop', None, token=self.token)
        if tap is not None:
            tap.stopped = True
