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
            return {str(k)[:40]: str(v)[:10] for k, v in data.items()} if isinstance(data, dict) else {}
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
            self._days[key] = day
            if len(self._days) > NOTES_MAX:
                for old in sorted(self._days, key=self._days.get)[:len(self._days) - NOTES_MAX]:
                    del self._days[old]
            self._save()
            return True
