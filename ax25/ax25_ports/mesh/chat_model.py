"""
Tk free model of the mesh chat console (GUI window 'mesh_chat' and the sysop CLI command MESH).

    MeshChatLog (text_bridge) ── listener, port thread ──▶ MeshChatModel inbox (bounded, lock)
                                                             │ take_new() in the Tk thread (after()) / CLI
                                                             ▼
                                                        formatted lines

The model never touches widgets: the window polls take_new() from the Tk main loop (thread rule of
gui/guiToplevelBase.py). Senders are shown with the call of the sysop's table bridge_nodes, the only identity a
mesh sender has (rights list L21). Message texts are user data: shown, never logged.
"""
import threading
import time
from collections import deque

from cfg.logger_config import logger
from ax25.ax25_ports.mesh.config import BROADCAST_ID, MESHCORE_PORT_TYPE, PORT_TYPE as MESHTASTIC_PORT_TYPE
from ax25.ax25_ports.mesh.codec import split_utf8
from ax25.ax25_ports.mesh.text_bridge import get_chat_log
from ax25.ax25_ports.mesh.mesh_chat_const import (    # noqa: F401  R63: the old names stay
    CLI_LINES,
    INBOX_MAX,
    SEND_BRIDGE_OFF,
    SEND_EMPTY,
    SEND_FAILED,
    SEND_LIMIT,
    SEND_NO_PORT,
    SEND_OFFLINE,
    SEND_OK,
    SEND_UNKNOWN_DEST,
)


def mesh_ports(port_handler) -> dict:
    """ {port_id: port} of all mesh ports (Meshtastic, MeshCore) of the port handler. Never raises. """
    try:
        ports = port_handler.get_all_ports() if port_handler is not None else {}
    except Exception as ex:
        logger.error(f'Mesh chat: port list failed: {ex!r}')
        return {}
    return {port_id: port for port_id, port in sorted((ports or {}).items())
            if getattr(port, 'is_mesh_port', False)}


def stopped_mesh_ports(port_handler, port_cfgs: dict) -> dict:
    """ GCV-94 (blackbox E14.47): {port_id: (name, reason)} of the mesh ports in the port settings that do not run
        (a failed port is not in the port handler, e.g. Meshtastic without its python package). Never raises. """
    running = mesh_ports(port_handler)
    out = {}
    for port_id, cfg in sorted((port_cfgs or {}).items()):
        typ = str((cfg or {}).get('parm_PortTyp', '') or '')
        if typ not in (MESHTASTIC_PORT_TYPE, MESHCORE_PORT_TYPE) or port_id in running:
            continue
        reason = 'not started (see the port log)'
        if typ == MESHTASTIC_PORT_TYPE:
            try:
                from ax25.ax25_ports.mesh.link import library_available
                ok, why = library_available()
            except Exception as ex:      # noqa: BLE001  the check itself must not break the list
                ok, why = False, repr(ex)
            if not ok:
                reason = f'not started: {why}'
        name = str(cfg.get('parm_PortName', '') or ('Meshtastic' if typ == MESHTASTIC_PORT_TYPE else 'MeshCore'))
        out[port_id] = (name, reason)
    return out


def port_is_connected(port) -> bool:
    link = getattr(port, 'link', None)
    return bool(link is not None and getattr(link, 'is_connected', False))


def bridge_nodes(port) -> dict:
    """ {node: call} of the sysop's table of a mesh port. """
    cfg = getattr(port, 'mesh_cfg', None) or {}
    return dict(cfg.get('bridge_nodes') or {})


def call_of(port, node: str) -> str:
    return bridge_nodes(port).get(node, '') if port is not None else ''


def node_of(port, call: str) -> str:
    """ Node of a call of the sysop's table ('' if not there). No free node ids: only known nodes. """
    call = str(call or '').strip().upper()
    for node, node_call in bridge_nodes(port).items():
        if str(node_call).upper() == call:
            return node
    return ''


class MeshChatModel:
    def __init__(self, port_handler=None, chat_log=None, clock=time.time):
        self._port_handler = port_handler
        self._log = chat_log if chat_log is not None else get_chat_log()
        self._clock = clock
        self._inbox = deque(maxlen=INBOX_MAX)
        self._lock = threading.Lock()
        self._attached = False
        self.port_id = None             # None: all mesh ports
        self.direct_only = False

    # ------------------------------------------------------------------ life cycle
    def attach(self) -> list:
        """ Register as listener; returns the history (filtered). Call once when the view opens. """
        if not self._attached:
            self._log.add_listener(self._on_entry)
            self._attached = True
        return self.history()

    def detach(self):
        """ Unregister (view closed): no listener on a dead window. """
        if self._attached:
            self._log.remove_listener(self._on_entry)
            self._attached = False
        with self._lock:
            self._inbox.clear()

    # ------------------------------------------------------------------ data
    def _on_entry(self, entry: dict):
        # port thread: only store, never format or touch widgets here
        with self._lock:
            self._inbox.append(entry)

    def take_new(self) -> list:
        """ New entries since the last call that pass the filter (Tk thread / CLI). """
        with self._lock:
            entries = list(self._inbox)
            self._inbox.clear()
        return [entry for entry in entries if self.wanted(entry)]

    def history(self, limit: int = 0) -> list:
        entries = [entry for entry in self._log.lines() if self.wanted(entry)]
        return entries[-limit:] if limit else entries

    def wanted(self, entry: dict) -> bool:
        if self.port_id is not None and entry.get('port_id') != self.port_id:
            return False
        return not (self.direct_only and not entry.get('direct'))

    # ------------------------------------------------------------------ ports
    def ports(self) -> list:
        """ [(port_id, name, connected, bridge_on)] of all mesh ports. """
        rows = []
        for port_id, port in mesh_ports(self._port_handler).items():
            name = getattr(port, 'portname', '') or getattr(port, 'backend_name', 'Mesh')
            rows.append((port_id, name, port_is_connected(port), getattr(port, 'bridge', None) is not None))
        return rows

    def port(self, port_id):
        return mesh_ports(self._port_handler).get(port_id)

    def stopped_ports(self) -> dict:
        """ {port_id: (name, reason)}: mesh ports of the settings that do not run (GCV-94) """
        try:
            from cfg.popt_config import POPT_CFG
            cfgs = POPT_CFG.get_port_CFGs()
        except Exception as ex:      # noqa: BLE001  no config (tests, early start): no stopped ports
            logger.debug(f'Mesh chat: port settings not readable: {ex!r}')
            cfgs = {}
        return stopped_mesh_ports(self._port_handler, cfgs)

    def dest_calls(self, port_id) -> list:
        """ Calls the sysop may send a direct message to: the table bridge_nodes of the port. """
        return sorted({str(call).upper() for call in bridge_nodes(self.port(port_id)).values() if call})

    def chunk_info(self, port_id, text: str) -> tuple:
        """ (bytes, packets, bytes per packet) of a text for the port's backend. """
        port = self.port(port_id)
        chunk = int(getattr(port, 'text_chunk', 0) or 200)
        data = str(text or '').strip()
        size = len(data.encode('utf-8'))
        return size, (len(split_utf8(data, chunk)) if data else 0), chunk

    # ------------------------------------------------------------------ format
    def format_entry(self, entry: dict, own: str = '') -> tuple:
        """ (time 'HH:MM', who, marker, text, tag) - tag: rx | tx | direct """
        port = self.port(entry.get('port_id'))
        stamp = time.strftime('%H:%M', time.localtime(entry.get('time', self._clock())))
        direct = bool(entry.get('direct'))
        if entry.get('dir') == 'tx':
            dest = '' if entry.get('node') == BROADCAST_ID else (call_of(port, entry.get('node', ''))
                                                                  or entry.get('node', ''))
            who = own or '>>'
            marker = f'> {dest}' if dest else '>'
            return stamp, who, marker, entry.get('text', ''), 'tx'
        who = entry.get('call') or call_of(port, entry.get('node', '')) or entry.get('node', '')
        return stamp, who, ('*' if direct else ':'), entry.get('text', ''), ('direct' if direct else 'rx')

    def format_line(self, entry: dict, own: str = '') -> str:
        stamp, who, marker, text, _tag = self.format_entry(entry, own)
        port = f"P{entry.get('port_id')} " if self.port_id is None else ''
        return f'{stamp} {port}{who} {marker} {text}'

    # ------------------------------------------------------------------ send (any thread, never blocks)
    def send(self, port_id, text: str, dest_call: str = '') -> str:
        """ Text to the channel (dest_call '') or to a node of bridge_nodes. Returns a SEND_* key. """
        text = str(text or '').strip()
        if not text:
            return SEND_EMPTY
        port = self.port(port_id)
        if port is None:
            return SEND_NO_PORT
        bridge = getattr(port, 'bridge', None)
        if bridge is None:
            return SEND_BRIDGE_OFF
        if not port_is_connected(port):
            return SEND_OFFLINE
        dest = BROADCAST_ID
        if dest_call:
            dest = node_of(port, dest_call)
            if not dest:
                return SEND_UNKNOWN_DEST
        limited = bridge.stats.get('tx_limited', 0)
        try:
            ok = port.mesh_send_text(text, dest)
        except Exception as ex:
            logger.error(f'Mesh chat: send on port {port_id} failed: {ex!r}')
            return SEND_FAILED
        if ok:
            return SEND_OK
        return SEND_LIMIT if bridge.stats.get('tx_limited', 0) > limited else SEND_FAILED
