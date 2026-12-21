"""
TNC terminal window (PRIO 35c), Tk free: the targets the window can talk to.

A target is one PoPT port the window can be the terminal of. TermModel (term_model.py) only talks to a
TermTarget, never to a port or a transport, so another kind of target fits in later without touching the model
or the window:
* EmuTarget (now): a running TNC2-EMU port. The window is its local client (TNC2EMUPort.attach_local, first
  come, first served, one client per port); PoPT keeps running the port.
* later, PRIO_LISTE "Echter TNC ... TNC-Terminal am echten TNC" (not built): a serial KISS port with a real TNC.
  That target is `exclusive`: connecting takes the device away from PoPT for the time the window has it (links
  cleanly ended first, port device closed), detaching switches the TNC back to KISS and reopens the port. The
  model asks the window to confirm first (confirm_text), the target does the rest in attach()/detach().

Thread rule: every method runs in the GUI thread; the port side behind it is thread safe (LocalTransport).
Messages are (string tab key, args) like in the model.
"""
from ax25.ax25_ports.tnc_emu.config import PORT_TYPE as EMU_PORT_TYPE


class TermTarget:
    """ interface; one instance per port and connection attempt """
    kind = ''
    exclusive = False           # True: connecting takes the device away from PoPT (ask first: confirm_text)

    def __init__(self, port_id, port):
        self.port_id = port_id
        self.port = port

    @classmethod
    def matches(cls, port) -> bool:
        return False

    @property
    def label(self) -> str:
        name = str(getattr(self.port, 'portname', '') or '')
        return f'{self.port_id}: {name}' if name else str(self.port_id)

    def confirm_text(self) -> tuple:
        """ (text key, args) the window shows as a yes/no question before attach(); () = no question """
        return ()

    def occupant(self) -> str:
        """ who has the port now ('' = free) """
        return ''

    # -- connection (GUI thread)
    def attach(self) -> tuple:
        """ () when connected, else the message (text key, args) why not """
        raise NotImplementedError

    def detach(self):
        raise NotImplementedError

    @property
    def closed(self) -> bool:
        """ the port side ended the connection (port stopped, taken over) """
        raise NotImplementedError

    def closed_message(self) -> tuple:
        return 't2e_term_closed', (self.port_id,)

    # -- data
    def send(self, data: bytes) -> bool:
        """ False: the port takes nothing right now (buffer full) """
        raise NotImplementedError

    def take(self) -> bytes:
        raise NotImplementedError

    # -- state shown in the window
    def mode(self) -> str:
        return ''

    def channel(self) -> int:
        return 0

    def channel_count(self) -> int:
        return 0

    # -- read-only host mode tap (PRIO 35d); targets without it keep supports_tap False
    supports_tap = False

    def start_tap(self):
        """ -> tap with take() -> [(direction, bytes)] and .stopped, or None """
        return None

    def stop_tap(self, tap):
        pass


class EmuTarget(TermTarget):
    """ a running TNC2-EMU port; the window is its local client """
    kind = 'emu'

    def __init__(self, port_id, port):
        super().__init__(port_id, port)
        self.local = None

    @classmethod
    def matches(cls, port) -> bool:
        return getattr(port, 'port_kind', '') == EMU_PORT_TYPE and bool(getattr(port, 'device_is_running', False))

    def occupant(self) -> str:
        return self.port.occupant()

    def attach(self) -> tuple:
        local, why = self.port.attach_local()
        if local is None:
            if why == 'stopped':
                return 't2e_term_stopped', (self.port_id,)
            return 't2e_term_busy', (self.port_id, why)
        self.local = local
        return ()

    def detach(self):
        if self.local is not None:
            self.port.detach_local(self.local)
            self.local = None

    @property
    def closed(self) -> bool:
        return self.local is None or bool(self.local.closed)

    def closed_message(self) -> tuple:
        busy_with = getattr(self.local, 'busy_with', '') if self.local is not None else ''
        if busy_with:
            return 't2e_term_busy', (self.port_id, busy_with)
        return super().closed_message()

    def send(self, data: bytes) -> bool:
        return self.local is not None and bool(self.local.send(data))

    def take(self) -> bytes:
        return self.local.take() if self.local is not None else b''

    def _session(self):
        return getattr(self.port, 'session', None)

    def mode(self) -> str:
        return str(getattr(self._session(), 'mode', '') or '')

    def channel(self) -> int:
        cmds = getattr(self._session(), 'cmds', None)
        return int(getattr(cmds, 'selected', 0) or 0)

    def channel_count(self) -> int:
        return int(getattr(self._session(), 'channel_count', 0) or 0)

    supports_tap = True

    def start_tap(self):
        return self.port.start_host_tap()

    def stop_tap(self, tap):
        self.port.stop_host_tap(tap)


# kinds the window offers, in this order; a SerialTncTarget joins here later (see the module text)
TARGET_KINDS = (EmuTarget,)


def find_targets(port_handler, kinds=TARGET_KINDS) -> dict:
    """ {port_id: target} of the ports the window can be the terminal of, sorted by port id """
    try:
        ports = port_handler.get_all_ports() if port_handler is not None else {}
    except Exception:      # port list read from the GUI thread while ports start or stop: show none this time
        return {}
    found = {}
    for port_id, port in sorted((ports or {}).items()):
        for kind in kinds:
            if kind.matches(port):
                found[port_id] = kind(port_id, port)
                break
    return found
