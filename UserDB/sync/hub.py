"""The one UDS1 sync hub of the running PoPT (S3c): made on first use from the core's user DB, the partner/key
file and the cursor file. The transport (PRP OPT 29, DEV-PRP) and the facade (UserDB/userdb_sync_ui_port.py) both
reach it through get_hub(core). Tk-free."""
import threading

_HOLD = {}
_LOCK = threading.Lock()


def _own_calls() -> list:
    try:
        from cfg.popt_config import POPT_CFG
        return list(POPT_CFG.get_stat_CFG_keys() or ())
    except Exception:           # no config (tools, tests): no own calls, nothing is taken as ours
        return []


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
            _HOLD['hub'] = hub
    return hub


def reset():
    """ tests: forget the hub """
    with _LOCK:
        _HOLD.clear()
