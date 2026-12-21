"""
TNC terminal window (PRIO 35c), Tk free: the targets the window can talk to.

A target is one PoPT port the window can be the terminal of. TermModel (term_model.py) only talks to a
TermTarget, never to a port or a transport, so another kind of target fits in later without touching the model
or the window:
* EmuTarget (now): a running TNC2-EMU port. The window is its local client (TNC2EMUPort.attach_local, first
  come, first served, one client per port); PoPT keeps running the port.
* SerialTncTarget (PRIO 45c): a serial KISS port with a real TNC. It is `exclusive`: connecting takes the device
  away from PoPT for the time the window has it (PortManager.lend_port: services end, links cleanly ended, KISS
  end commands, device closed), then the window opens the serial line itself. Detaching (or losing the line)
  closes it and returns the port (PortManager.return_port: the port opens again and its start commands put the
  TNC back into KISS). The model asks the window to confirm first (confirm_text). Lending and returning block
  for seconds: they run in a worker thread; until the line is open the target is `pending`.

Thread rule: every method runs in the GUI thread; the port side behind it is thread safe (LocalTransport; the
worker of SerialTncTarget only hands over the opened device under a lock).
Messages are (string tab key, args) like in the model.
"""
import threading

from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from ax25.ax25_ports.serial_opt import serial
from ax25.ax25_ports.tnc_emu.config import PORT_TYPE as EMU_PORT_TYPE
from cfg.logger_config import logger
from fnc.os_fnc import is_macos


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

    def pending(self) -> tuple:
        """ (text key, args) while the target is still getting ready (input waits), else () """
        return ()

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


class SerialTncTarget(TermTarget):
    """ PRIO 45c: a real TNC on a running serial KISS port (no Multi-CH slave); exclusive """
    kind = 'serial'
    exclusive = True
    READ_MAX = 4096

    def __init__(self, port_id, port, opener=None):
        super().__init__(port_id, port)
        self._lock = threading.Lock()
        self._opener = opener or self._open_serial
        self._device = None
        self._state = 'idle'            # idle, lending, open, failed, closed, returned
        self._why = ''
        self._worker = None
        self._wanted = False            # the window still wants the line (False after detach)
        self._param = tuple(getattr(port, '_port_param', ('', 0)) or ('', 0))
        self._cfg = dict(getattr(port, '_port_cfg', {}) or {})

    @classmethod
    def matches(cls, port) -> bool:
        if not isinstance(port, KISSSerial) or not getattr(port, 'device_is_running', False):
            return False
        return not port.is_multi_ch_slave()

    def _manager(self):
        handler = getattr(self.port, 'popt_handler', None)
        return getattr(handler, 'port_manager', None)

    def confirm_text(self) -> tuple:
        links = len(getattr(self.port, 'connections', {}) or {})
        return 't2e_term_lend_ask', (self.port_id, links)

    def occupant(self) -> str:
        return ''

    # -- connection
    def attach(self) -> tuple:
        manager = self._manager()
        if manager is None or not hasattr(manager, 'lend_port'):
            return 't2e_term_stopped', (self.port_id,)
        self._wanted, self._state = True, 'lending'
        self._worker = threading.Thread(target=self._lend, args=(manager,), name=f'tnc_term_lend-{self.port_id}',
                                        daemon=True)
        self._worker.start()
        return ()

    def _lend(self, manager):
        """ worker: take the port from PoPT, open the line; on any failure give the port back """
        try:
            lent = manager.lend_port(self.port_id, on_shutdown=self._shutdown)
        except Exception as ex:                 # the worker must never leave the target 'lending'
            logger.error(f'Port {self.port_id}: TNC terminal: lending failed: {ex!r}')
            lent = False
        if not lent:
            self._set('failed', 'lend')
            return
        try:
            device = self._opener()
        except Exception as ex:
            logger.warning(f'Port {self.port_id}: TNC terminal: serial open failed: {ex!r}')
            self._set('failed', str(ex)[:60])
            manager.return_port(self.port_id)
            return
        with self._lock:
            if self._wanted:
                self._device, self._state = device, 'open'
                return
        self._close_device(device)              # the window gave up meanwhile
        manager.return_port(self.port_id)

    def _open_serial(self):
        device = serial.Serial(self._param[0], self._param[1], timeout=0)
        if is_macos() or self._cfg.get('parm_serial_apply_lines', False):     # as KISSSerial (F3)
            device.dtr = bool(self._cfg.get('parm_serial_dtr', True))
            device.rts = bool(self._cfg.get('parm_serial_rts', True))
            device.xonxoff = bool(self._cfg.get('parm_serial_xonxoff', False))
        return device

    def _set(self, state, why=''):
        with self._lock:
            self._state, self._why = state, why

    @staticmethod
    def _close_device(device):
        try:
            device.close()
        except Exception as ex:
            logger.warning(f'TNC terminal: serial close failed: {ex!r}')

    def _shutdown(self):
        """ PortManager: PoPT ends while the port is lent: close the line, nothing is reopened """
        with self._lock:
            device, self._device, self._wanted, self._state = self._device, None, False, 'closed'
        if device is not None:
            self._close_device(device)

    def detach(self):
        with self._lock:
            device, self._device, self._wanted = self._device, None, False
            state = self._state
            if state in ('open', 'failed', 'lost'):
                self._state = 'returned'
        if device is not None:
            self._close_device(device)
        if state in ('open', 'lost'):
            manager = self._manager()
            threading.Thread(target=manager.return_port, args=(self.port_id,), daemon=True,
                             name=f'tnc_term_return-{self.port_id}').start()
        # 'lending': the worker sees _wanted False and gives the port back itself

    @property
    def closed(self) -> bool:
        return self._state in ('failed', 'lost', 'closed', 'returned')

    def closed_message(self) -> tuple:
        if self._state == 'failed':
            return 't2e_term_lend_failed', (self.port_id, self._why)
        if self._state == 'lost':
            return 't2e_term_serial_lost', (self.port_id,)
        return super().closed_message()

    def pending(self) -> tuple:
        return ('t2e_term_lending', (self.port_id,)) if self._state == 'lending' else ()

    # -- data
    def _lost(self, ex):
        logger.warning(f'Port {self.port_id}: TNC terminal: serial line lost: {ex!r}')
        with self._lock:
            device, self._device, self._state = self._device, None, 'lost'
        if device is not None:
            self._close_device(device)

    def send(self, data: bytes) -> bool:
        device = self._device
        if device is None:
            return False
        try:
            device.write(bytes(data))
        except Exception as ex:
            self._lost(ex)
            return False
        return True

    def take(self) -> bytes:
        device = self._device
        if device is None:
            return b''
        try:
            waiting = int(getattr(device, 'in_waiting', 0) or 0)
            return bytes(device.read(min(waiting, self.READ_MAX))) if waiting else b''
        except Exception as ex:
            self._lost(ex)
            return b''


# kinds the window offers, in this order
TARGET_KINDS = (EmuTarget, SerialTncTarget)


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
