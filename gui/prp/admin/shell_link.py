"""
PRIO 104 K6: the console's Linux shell of one station as the PRP admin window sees it through the facade
(prp/prp_shell/ui_port.py): rows (prp.shell_client), ops (prp.shell_client_send), the pair's key
(prp.shell_key_set). Signing, tags and the key stay in the core (prp/prp_shell/client.py). Tk-free.
"""
from gui.guiMain.ui_access import core_call_result, core_call_then, core_query


class ShellLink:
    def __init__(self, station):
        self._station = station             # StationProxy (ch_id, uid, the window as owner)

    def _ids(self):
        return {'ch_id': self._station.ch_id, 'uid': self._station.uid}

    def rows(self, since: int = 0):
        """ the core's rows after since, None without an answer (no core, refused) """
        return core_query(self._station._owner, 'prp.shell_client', since=int(since), **self._ids())

    def remote(self) -> bool:
        """ R73 (gap audit R2): a remote GUI - prp.shell_client is CORE_ONLY, rows() never answers there """
        try:
            from gui.settings import core_link
            return core_link.remote(self._station._owner)
        except Exception:       # noqa: BLE001 - no window: not remote
            return False

    def send(self, op: str, done, line: str = '') -> bool:
        return bool(core_call_then(self._station._owner, 'prp.shell_client_send', done, op=op, line=line,
                                   **self._ids()))

    def set_key(self, own: str, peer: str, secret: str, done) -> bool:
        return bool(core_call_result(self._station._owner, 'prp.shell_key_set', done, own=own, peer=peer,
                                     secret=secret))
