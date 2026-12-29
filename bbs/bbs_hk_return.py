"""
BBS housekeeping: the return of a PN without a way (doc/protokolle/bbs_housekeeping.md 5; SECURITY>BBS-127 KANN 1).

Returns(folder) keeps the memory: at most one return per BID (365 days) and at most hk_return_per_day returns a
UTC day in all (the lowest R: line can be forged). data/bbs/hk_returns.json, 0600, written atomically, at most
MAX_BIDS rows, loaded once per night (SECURITY>BBS-130 KANN 1) and saved before each send (reserve, SOLL 1). The
text is bbs_housekeeping.return_mail; the BBS sends it as a PN of this box.
No Tk, no DB.
"""
import json
import os
import tempfile
import time

KEEP_S = 365 * 86400
MAX_BIDS = 5000
FILE = 'hk_returns.json'


class Returns:
    def __init__(self, folder: str, clock=time.time):
        self._path = os.path.join(folder, FILE) if folder else ''
        self._clock = clock
        self._state = self._load()

    def _load(self) -> dict:
        try:
            with open(self._path, 'r', encoding='UTF-8') as f:
                raw = json.load(f)
        except (OSError, ValueError, TypeError):
            raw = {}
        bids = raw.get('bids') if isinstance(raw, dict) else None
        day = raw.get('day') if isinstance(raw, dict) else None
        n = raw.get('n') if isinstance(raw, dict) else None
        return dict(bids={str(k)[:12]: float(v) for k, v in (bids or {}).items()
                          if isinstance(v, (int, float)) and not isinstance(v, bool)} if isinstance(bids, dict) else {},
                    day=day if isinstance(day, str) else '', n=n if isinstance(n, int) and n >= 0 else 0)

    def _today(self) -> str:
        return time.strftime('%Y-%m-%d', time.gmtime(self._clock()))

    def may(self, bid: str, per_day: int) -> bool:
        """ no return for this BID yet and the day limit not reached """
        bid = str(bid or '').strip()[:12]
        if not bid or bid in self._state['bids'] or per_day <= 0:
            return False
        return self._state['n'] < per_day if self._state['day'] == self._today() else True

    def reserve(self, bid: str) -> bool:
        """ SECURITY>BBS-130 SOLL 1 (fail-closed): note the BID and save BEFORE the mail is sent. False when the
            memory cannot be written - then nothing is sent (the BID stays used even when the send fails later) """
        try:
            self.note(bid)
        except OSError:
            return False
        return bool(self._path)

    def note(self, bid: str):
        now = self._clock()
        today = self._today()
        if self._state['day'] != today:
            self._state['day'], self._state['n'] = today, 0
        self._state['n'] += 1
        bids = {k: v for k, v in self._state['bids'].items() if now - v < KEEP_S}
        bids[str(bid).strip()[:12]] = now
        if len(bids) > MAX_BIDS:
            bids = dict(sorted(bids.items(), key=lambda kv: kv[1])[-MAX_BIDS:])
        self._state['bids'] = bids
        self._save()

    def _save(self):
        if not self._path:
            return
        folder = os.path.dirname(self._path)
        fd, tmp = tempfile.mkstemp(prefix='.hk_returns_', suffix='.tmp', dir=folder)       # 0600
        try:
            with os.fdopen(fd, 'w', encoding='UTF-8') as f:
                json.dump(self._state, f)
            os.replace(tmp, self._path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
