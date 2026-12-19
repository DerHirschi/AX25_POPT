"""PRP remote monitor packets per remote UID – Tk-free buffer (DEV-GUI G3).

Before, the GUI kept a deque (10 000 packets) for every UID it ever saw: the dict grew with each
remote connection. Now only the MAX_UIDS most recently active UIDs are kept (least recently used goes).
Readers get a plain dict {uid: deque} like before (get_remote_monitor_pack_buffer()).
"""
from collections import OrderedDict, deque

MAX_PACKS = 10000           # packets per UID (as before)
MAX_UIDS  = 5               # remote connections kept


class RemoteMonBuffers:
    def __init__(self, max_uids: int = MAX_UIDS, max_packs: int = MAX_PACKS):
        self.max_uids = max(1, int(max_uids))
        self.max_packs = max(1, int(max_packs))
        self._bufs = OrderedDict()

    def _get(self, uid) -> deque:
        buf = self._bufs.get(uid)
        if buf is None:
            buf = deque(maxlen=self.max_packs)
            self._bufs[uid] = buf
        self._bufs.move_to_end(uid)
        while len(self._bufs) > self.max_uids:
            self._bufs.popitem(last=False)
        return buf

    def init_uid(self, uid):
        self._get(uid)

    def append(self, uid, pack):
        self._get(uid).append(pack)

    def as_dict(self) -> dict:
        return dict(self._bufs)

    def __len__(self):
        return len(self._bufs)
