"""The one UDS1 sync hub of the running PoPT (S3c): made on first use from the core's user DB, the partner/key
file and the cursor file. The transport (PRP OPT 29, DEV-PRP) and the facade (UserDB/userdb_sync_ui_port.py) both
reach it through get_hub(core). Tk-free."""
import threading
from cfg.logger_config import logger

_HOLD = {}
_LOCK = threading.Lock()


def _own_calls() -> list:
    """ Every own call of this PoPT for rule 0 (a partner never changes the own station, SECURITY>USERDB-32):
        the central list of the security system (stations, BBS, node with aliases, pipes, converse and every
        registered provider), plus the station configs and the port station calls. Fail closed: a provider that
        could not be read, or no own call at all, raises OwnCallsUnknown - then there is no preview and no apply """
    from UserDB.sync.session import OwnCallsUnknown
    calls = []
    try:
        from cfg.popt_config import POPT_CFG
        calls.extend(POPT_CFG.get_stat_CFG_keys() or ())        # first: the first station is "us" in a tie
        from core.security import get_security
        guard = getattr(get_security(), 'own_calls', None)
        now = getattr(guard, 'own_calls_now', None)
        if not callable(now):                   # null security API: the central list is not known (USERDB-33)
            raise OwnCallsUnknown('no_guard')
        calls.extend(now())
        if getattr(guard, '_area_errors', None):
            raise OwnCallsUnknown('area')
        from core.routing.config import get_own_calls
        calls.extend(get_own_calls(POPT_CFG))
    except OwnCallsUnknown:
        raise
    except Exception as ex:
        raise OwnCallsUnknown(type(ex).__name__)
    calls = list(dict.fromkeys(str(c).strip().upper() for c in calls if str(c or '').strip()))
    if not calls:
        raise OwnCallsUnknown('empty')
    return calls


def get_hub(core=None):
    """ the SyncHub; core gives the user DB (core.get_userDB()), else the UserDB singleton """
    hub = _HOLD.get('hub')
    if hub is not None:
        return hub
    with _LOCK:
        hub = _HOLD.get('hub')
        if hub is None:
            from UserDB.sync.keys import SyncPartners
            from UserDB.sync.session import SyncHub
            from UserDB.sync.state import SyncState
            get_db = getattr(core, 'get_userDB', None)
            if callable(get_db):
                db = get_db()
            else:
                from UserDB.UserDBmain import get_user_db
                db = get_user_db()
            hub = SyncHub(db, SyncPartners(), SyncState(), own_calls=_own_calls)
            hub.g_source = _HOLD.get('g_source')
            _HOLD['hub'] = hub
    return hub


def wire_g(core):
    """ PRIO 122 S3a: the core start hands itself over - field G (UserDB/sync/infra) needs its MH, NET/ROM table
        and connect history. Never raises; not wired = no G. """
    try:
        from UserDB.sync import infra
        source = infra.g_source(core)
        with _LOCK:
            _HOLD['g_source'] = source
            hub = _HOLD.get('hub')
            if hub is not None:
                hub.g_source = source
    except Exception as ex:     # noqa: BLE001 - G stays off, the core goes on
        logger.error(f"User-DB sync: G not wired ({type(ex).__name__})")


def reset():
    """ tests: forget the hub """
    with _LOCK:
        _HOLD.clear()
