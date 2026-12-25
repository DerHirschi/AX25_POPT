""" Glue between the QSO spooler and core.boxmail (Tk thread, called from QsoFrame._update_qso_spooler).

One observer per GUI root; one store per own call. The switch is the GUI parameter 'gui_parm_boxmail_on'
(missing = on, as the sketch says: on by default, passive only). """
from cfg.popt_config import POPT_CFG
from core.boxmail.observer import BoxMailObserver
from core.boxmail.store import BoxMailStore, root_for

CFG_KEY = 'gui_parm_boxmail_on'


def is_enabled() -> bool:
    return POPT_CFG.get_guiPARM_main_param_by_key(CFG_KEY) is not False


def set_enabled(on: bool, owner=None):
    """ the switch on the Box mail page (KOORDINATION>GUI-107); takes effect at once, saved with the GUI config.
        Written through the config mirror of the main window (GUI area, never sent to the core; Fern-GUI S2) """
    from gui.guiMain import ui_access
    parm = POPT_CFG.load_guiPARM_main()
    parm[CFG_KEY] = bool(on)
    ui_access.gui_cfg_set(owner, 'gui_main_parm', parm)


class BoxMailHub:
    def __init__(self, enabled=is_enabled):
        self._stores = {}
        self.observer = BoxMailObserver(self.store_for, enabled=enabled)

    def store_for(self, own_call: str):
        own = str(own_call or '').upper()
        if own not in self._stores:
            root = root_for(own)
            self._stores[own] = BoxMailStore(root) if root else None
        return self._stores[own]

    def feed(self, conn, kind: str, data: bytes):
        """ kind 'RX' or 'TX' (the spooler's tag); data as in rx_tx_buf_guiData """
        if not isinstance(data, (bytes, bytearray)):
            return
        enc = 'UTF-8'
        ent = getattr(conn, 'user_db_ent', None)
        if ent:
            enc = str(getattr(ent, 'Encoding', '') or 'UTF-8')
        try:
            text = bytes(data).decode(enc, 'ignore')
        except LookupError:
            text = bytes(data).decode('UTF-8', 'ignore')
        if _incoming(conn):
            return      # only boxes we connected to: a station connecting to us is no box (security hunt r42)
        own, box, key = str(conn.my_call_str), str(conn.to_call_str), conn.ch_index
        if kind == 'RX':
            self.observer.feed_rx(key, own, box, text)
        else:
            self.observer.feed_tx(key, own, box, text)


def _incoming(conn) -> bool:
    flag = getattr(conn, 'is_incoming_conn', False)
    try:
        return bool(flag() if callable(flag) else flag)
    except Exception:
        return True         # unknown: not observed (fail closed, SECURITY>GUI-21)


def get_hub(gui_root) -> BoxMailHub:
    hub = getattr(gui_root, '_boxmail_hub', None)
    if hub is None:
        hub = BoxMailHub()
        try:
            gui_root._boxmail_hub = hub
        except AttributeError:
            pass                # a root without attributes (tests): a fresh hub each time, nothing kept
    return hub


def core_hub_active() -> bool:
    """ R62b: the core has its box mail hub (area boxmail registered, DEV-Core taps the RX/TX path): then the GUI
        feeds nothing - one observer only, never two writers of the same files """
    from gui.guiMain.ui_access import has_query
    return has_query('boxmail.list')


def feed(gui_root, conn, kind: str, data):
    """ never lets the QSO window fail: the observer is a passive extra """
    if core_hub_active():
        return
    try:
        get_hub(gui_root).feed(conn, kind, data)
    except Exception as ex:      # noqa: BLE001 - must not break the QSO output
        from cfg.logger_config import logger
        logger.warning(f"Box mail: observer failed: {ex!r}")


def tick(gui_root):
    """ settles finished reads also while the side tab is hidden (side frame tasker) """
    hub = getattr(gui_root, '_boxmail_hub', None)
    if hub is None:
        return
    try:
        hub.observer.tick()
    except Exception as ex:      # noqa: BLE001 - must not break the side frame tasker
        from cfg.logger_config import logger
        logger.warning(f"Box mail: tick failed: {ex!r}")
