"""
PRIO 77 K1: shell keys - 16 random bytes per pair admin call <-> own station, entered by hand at both ends,
never sent (SECURITY>PRP-23 MUSS-A). File data/prp_shell_keys.json: 0600, atomic, folder fsync, in DENIED_NAMES,
not in popt_cfg (no export, no import). Same store as PRP over UI (prp/prp_ui/ui_sig.UISigStore); the shell uses
only the keys - its counters live per session (the session key is new with every login, SECURITY>PRP-29).
"""
import logging
import os
import threading

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_ui.ui_sig import UISigStore, pair_id

FILE_NAME = 'prp_shell_keys.json'


class ShellKeyStore(UISigStore):
    LOG_NAME = 'PRP shell'
    OFF_TEXT = 'no shell'
    FILE_KEY = 'pair_key'      # leaks.KEY_MATERIAL and NEVER_READ match it (SECURITY>PRP-64 MUSS 2)

    def key(self, own, peer):
        """ the key bytes of the pair, or None (no key, broken file, any error: no shell) """
        try:
            with self._lock:
                self._load()
                if self._broken:
                    return None
                entry = self._pairs.get(pair_id(own, peer))
                return bytes.fromhex(entry['key']) if entry else None
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('prp_shell_key', type(ex).__name__),
                          f"PRP shell: key not readable ({type(ex).__name__}), no shell")
            return None


_STORE = None
_LOCK = threading.Lock()


def get_shell_store() -> ShellKeyStore:
    """ one object for server, client and settings """
    global _STORE
    with _LOCK:
        if _STORE is None:
            _STORE = ShellKeyStore(os.path.join(CFG_data_path, FILE_NAME))
        return _STORE
