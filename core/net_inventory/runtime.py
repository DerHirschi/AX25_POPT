"""Network inventory in the running PoPT (PRIO 63 B2): start, stop, config, store.

The core needs one line (DEV-Core):  self._net_inventory = start_net_inventory(self, self._shutdown)
after the routing engine was started. Factory: off (config key 'net_inventory', enabled False). Off, without
a database or with a database without the inventory methods, nothing is started and None comes back.
"""
import threading

from cfg.logger_config import logger
from core.net_inventory import catalog as cat
from core.net_inventory import profiles
from core.net_inventory.feeds import register_feeds
from core.net_inventory.inventory import NetInventory, register_aprs, register_netrom
from core.shutdown_steps import ShutdownStep

CFG_KEY = 'net_inventory'
STOP_DEADLINE = 15.0        # the last tick writes the buffer (at most a few transactions)


def read_cfg() -> dict:
    """ catalog.DEFAULTS overlaid with the config key 'net_inventory' (normalised by DEV-Config when its
        getter exists). Unknown keys and values of a wrong type are ignored. """
    cfg = dict(cat.DEFAULTS)
    raw = None
    try:
        from cfg.popt_config import POPT_CFG
        getter = getattr(POPT_CFG, 'get_net_inventory_cfg', None)
        raw = getter() if callable(getter) else POPT_CFG.get_CFG_by_key(CFG_KEY)
    except Exception as ex:     # config not readable: factory values, so the inventory stays off
        logger.warning(f"NetInventory: config '{CFG_KEY}' not readable, factory values: {ex!r}")
    if isinstance(raw, dict):
        for key, default in cat.DEFAULTS.items():
            value = raw.get(key, default)
            if isinstance(default, bool):
                if isinstance(value, bool):
                    cfg[key] = value
            elif isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                cfg[key] = value
    return cfg


def _port_names(handler) -> dict:
    """ {port_id: (name, type)} of the configured ports (net_port, U3). """
    from cfg.popt_config import POPT_CFG
    out = {}
    for port_id, pcfg in (POPT_CFG.get_port_CFGs() or {}).items():
        if isinstance(port_id, int) and isinstance(pcfg, dict):
            out[port_id] = (str(pcfg.get('parm_PortName', '') or ''), str(pcfg.get('parm_PortTyp', '') or ''))
    return out


def _own_node(handler) -> str:
    """ The first own station call of the config (base call): end of the MH 'heard' links """
    calls = _own_bases(handler)
    return str(calls[0]).upper().split('-', 1)[0] if calls else ''


def _own_bases(handler) -> list:
    """ Own station calls of the config: every SSID is own (like MH). """
    from cfg.popt_config import POPT_CFG
    return [c for c in (POPT_CFG.get_stat_CFG_keys() or []) if c]


class NetInventoryShutdownStep(ShutdownStep):
    """ Stops the worker; its last tick writes what is still in the buffer. """
    name = 'net_inventory'
    deadline = STOP_DEADLINE

    def __init__(self, inventory: NetInventory):
        self._inv = inventory
        self._thread = None

    def begin(self, port_id=None):
        if port_id is not None or self._thread is not None:
            return              # a port reinit does not stop the inventory
        self._thread = threading.Thread(target=self._inv.stop, name='NetInventoryStop', daemon=True)
        self._thread.start()

    def pending(self, port_id=None):
        if port_id is None and self._thread is not None and self._thread.is_alive():
            return ['Netz-Inventar: letzte Sichtungen schreiben']
        return []

    def force(self, port_id=None):
        if port_id is None and self._thread is not None and self._thread.is_alive():
            logger.warning("NetInventory: stop deadline reached, buffer not written")


def _age_userdb_wx(handler, inv) -> int:
    """ B18: pure APRS-WX user DB entries not seen for udb_wx_age_d days (UserDB/wx_age), by the sightings of
    this inventory """
    from UserDB import wx_age
    get = getattr(handler, 'get_userDB', None)
    user_db = get() if callable(get) else None
    if user_db is None or not callable(getattr(user_db, 'age_wx', None)):
        return 0
    return wx_age.run(user_db, inv.store, inv.cfg.get('udb_wx_age_d', wx_age.AGE_DEFAULT_D),
                      own_bases=_own_bases(handler))


def start_net_inventory(handler, shutdown=None):
    """ The running NetInventory, or None (off, no DB, DB without the inventory methods, error). """
    cfg = read_cfg()
    if not cfg['enabled']:
        logger.info("NetInventory: off (config net_inventory.enabled)")
        return None
    try:
        store = handler.get_database()
    except Exception as ex:     # no core DB: nothing to write to, so nothing is collected
        logger.warning(f"NetInventory: no database, not started: {ex!r}")
        return None
    if store is None or not callable(getattr(store, 'net_inventory_write', None)):
        logger.warning("NetInventory: database without inventory tables, not started")
        return None
    try:
        inv = NetInventory(store, cfg, ports=lambda: _port_names(handler), own_bases=lambda: _own_bases(handler))
        register_netrom(inv, handler)
        register_aprs(inv, handler)               # R41 S4: APRS over radio and APRS-IS (DEV-APRS feed)
        register_feeds(inv, handler, own_node=lambda: _own_node(handler))   # R46: MH, CON, BBS
        inv.register_profiles(profiles.FEED)      # T1: profiles of own connections (switched on only here)
        inv.add_daily(lambda: _age_userdb_wx(handler, inv))     # B18: only while the inventory runs
        inv.start()
    except Exception as ex:
        logger.error(f"NetInventory: start failed: {ex!r}", exc_info=True)
        return None
    if shutdown is not None:
        try:
            shutdown.register(NetInventoryShutdownStep(inv))
        except Exception as ex:     # without the step the worker (daemon) ends with the process
            logger.warning(f"NetInventory: shutdown step not registered: {ex!r}")
    logger.info(f"NetInventory: started, sources {', '.join(inv.summary()['sources'])}, every {cfg['pull_s']} s")
    return inv


def restart_net_inventory(handler, current, shutdown=None):
    """ B7 (Lücken-Audit R42): after the settings page saved 'net_inventory'. Stops the running inventory when it
    was switched off or its settings changed, starts it with the new settings when it is on. Returns the running
    inventory or None. Blocks while stopping (last tick): call it outside the Tk thread. """
    cfg = read_cfg()
    if current is not None:
        if cfg['enabled'] and getattr(current, 'cfg', None) == cfg and current.summary().get('running'):
            return current
        try:
            current.stop()
        except Exception as ex:
            logger.error(f"NetInventory: stop for the new settings failed: {ex!r}")
        if shutdown is not None:
            try:
                shutdown.unregister(NetInventoryShutdownStep.name)
            except Exception as ex:     # the step only stops an inventory that is already stopped
                logger.warning(f"NetInventory: shutdown step not removed: {ex!r}")
        logger.info("NetInventory: stopped (settings changed)")
    return start_net_inventory(handler, shutdown)


_RELOAD_LOCK = threading.Lock()


def reload_locked(handler, get_current, set_current, shutdown=None):
    """ USERDB-38: one reload at a time. Two quick saves give two threads; the second waits and then reads
    the inventory the first left, so there is never a second running inventory. """
    with _RELOAD_LOCK:
        set_current(restart_net_inventory(handler, get_current(), shutdown))
