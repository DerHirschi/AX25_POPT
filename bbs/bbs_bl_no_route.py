"""
R67 log levels (KOORDINATION go A3): a bulletin that no BL partner takes. The sysop PN comes once per distributor and
day, remembered over a restart (a small JSON file in the BBS data folder); every SB gives at most one throttled
WARNING. The user's answer at SB stays as before.
"""
import json
import os
import threading
import time

from cfg.logger_config import BBS_LOG

NOTES_FILE = 'bl_no_route_noted.json'
NOTES_MAX = 200                         # distributors remembered; the oldest days go first
DAY_MAX = 10                            # PNs per local day over all distributors (BBS hunt R67 H1)
COUNT_KEY = '#count'                    # 'YYYY-MM-DD=n' in the same file


def distributor(msg: dict) -> str:
    """ the key of a bulletin: its distributor ('@ EU'), else its topic """
    dist = str(msg.get('recipient_bbs', '') or '').strip().upper()
    return (dist or str(msg.get('receiver', '') or '').strip().upper())[:40] or '?'


class NoRouteNotes:
    def __init__(self, folder: str):
        self._file = os.path.join(folder, NOTES_FILE)
        self._lock = threading.Lock()
        self._days = None                # distributor -> 'YYYY-MM-DD' of the last PN, loaded on first use

    def _load(self) -> dict:
        try:
            with open(self._file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return {str(k)[:40]: str(v)[:16 if k == COUNT_KEY else 10] for k, v in data.items()} \
                if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as ex:
            BBS_LOG.warning(f'BL no route notes: {self._file} not readable, starting empty: {ex!r}')
            return {}

    def _save(self):
        from cfg.cfg_fnc import write_file_atomic
        data = json.dumps(self._days, sort_keys=True).encode('utf-8')
        try:
            os.makedirs(os.path.dirname(self._file) or '.', exist_ok=True)
            write_file_atomic(self._file, lambda f: f.write(data))
        except OSError as ex:
            BBS_LOG.warning(f'BL no route notes: {self._file} not written: {ex!r}')

    def first_today(self, key: str, now: float = None) -> bool:
        """ True once per key and local day (the sysop PN is due); remembered at once """
        day = time.strftime('%Y-%m-%d', time.localtime(time.time() if now is None else now))
        with self._lock:
            if self._days is None:
                self._days = self._load()
            if self._days.get(key) == day:
                return False
            # H1: the distributor is the user's choice - SB to @X1, @X2 ... gave one PN each (and after NOTES_MAX
            # the oldest were forgotten, the PN came again). At most DAY_MAX PNs a day over all distributors.
            c_day, _sep, c_n = str(self._days.get(COUNT_KEY, '')).partition('=')
            count = int(c_n) if c_day == day and c_n.isdigit() else 0
            if count >= DAY_MAX:
                return False
            self._days[key] = day
            self._days[COUNT_KEY] = f'{day}={count + 1}'
            days = [k for k in self._days if k != COUNT_KEY]
            if len(days) > NOTES_MAX:
                for old in sorted(days, key=self._days.get)[:len(days) - NOTES_MAX]:
                    del self._days[old]
            self._save()
            return True
