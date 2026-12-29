"""UDS1 state per partner (A3 S1): the receiver's cursor, data/UserDB_sync.json (doc/protokolle/userdb_sync.md 3.1).

    {"v": 1, "partners": {"<CALL>": {"cursor": <rev of the partner>, "last_full": <ts>}}}

Only numbers and calls; the HMAC keys come later (S3, with DEV-Security) and the file is already written with mode
0600. A broken or missing file means cursor 0 for everybody (the next sync is a full one: harmless, idempotent).
"""
import json
import os
import threading
import time

from cfg.cfg_fnc import write_file_atomic
from cfg.constant import CFG_data_path
from cfg.logger_config import logger
from UserDB.sync import uds1

STATE_FILE = 'UserDB_sync.json'
G_SENT_MAX = 2000                   # PRIO 122 S3a: G sent per partner
MAIL_SEEN_MAX = 16                  # PRIO 122 S4: parts of the last signed mail run per partner


class SyncState:
    def __init__(self, path: str = ''):
        self.path = path or os.path.join(CFG_data_path, STATE_FILE)
        self._lock = threading.Lock()
        self._partners = self._load()

    def _load(self) -> dict:
        try:
            with open(self.path, encoding='utf-8') as f:
                raw = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            return self._broken(type(e).__name__)
        out = {}
        partners = raw.get('partners') if isinstance(raw, dict) else None
        if not isinstance(partners, dict):
            return self._broken('form')
        for call, item in (partners.items() if isinstance(partners, dict) else ()):
            if not uds1.valid_call(call) or not isinstance(item, dict):
                continue
            out[call] = {k: v for k, v in item.items()
                         if k in ('cursor', 'last_full', 'offered', 'last_fetch', 'last_offer', 'served_full') and isinstance(v, int) and not isinstance(v, bool) and v >= 0}
            m = item.get('mail_seen')
            if isinstance(m, list) and len(m) == 2 and isinstance(m[0], int) and isinstance(m[1], list):
                out[call]['mail_seen'] = [m[0], [str(x)[:40] for x in m[1][:MAIL_SEEN_MAX]]]
            g = item.get('g_sent')
            if isinstance(g, dict):
                g = {c: d for c, d in list(g.items())[:G_SENT_MAX]
                     if uds1.valid_call(c) and isinstance(d, str) and len(d) == 6 and d.isdigit()}
                if g:
                    out[call]['g_sent'] = g
        return out

    def _broken(self, why: str) -> dict:
        """ KANN 2 (SECURITY>KOORDINATION-356): a broken cursor file is kept as .broken-<time> for the search of
            the fault, not written over; cursors start at 0 (a full fetch into a preview, harmless) """
        aside = f'{self.path}.broken-{int(time.time())}'
        try:
            os.replace(self.path, aside)
        except OSError:
            aside = ''
        logger.warning(f"User-DB sync: {os.path.basename(self.path)} broken ({why}), cursors start at 0"
                       + (f"; kept as {os.path.basename(aside)}" if aside else ''))
        return {}

    def _save(self):
        data = json.dumps({'v': 1, 'partners': self._partners}, sort_keys=True, indent=1).encode('utf-8')
        write_file_atomic(self.path, lambda f: f.write(data), mode=0o600)

    def cursor(self, partner: str) -> int:
        with self._lock:
            return self._partners.get(str(partner).upper(), {}).get('cursor', 0)

    def set_cursor(self, partner: str, rev_to: int, full: bool = False, now: int = 0) -> bool:
        """ After an applied DATA answer: cursor = rev_to (never backwards; a partner whose rev went down -
            new DB - is reset with reset()). Returns False for a bad call or value. """
        partner = str(partner).upper()
        if not uds1.valid_call(partner) or not isinstance(rev_to, int) or isinstance(rev_to, bool) or rev_to < 0:
            return False
        with self._lock:
            item = self._partners.setdefault(partner, {})
            item['cursor'] = max(item.get('cursor', 0), rev_to)
            if now:
                item['last_fetch'] = int(now)                # partner list (L1): last applied fetch
            if full and now:
                item['last_full'] = int(now)
            self._save()
        return True

    def set_cursor_from(self, partner: str, msg: 'uds1.Message', since: int, full: bool = False,
                        now: int = 0) -> int:
        """ Cursor from an applied DATA answer to our REQ since=<since>: r= is checked first (uds1.check_range,
            section 3.1); UDSError('range') leaves the cursor as it was. Returns the new cursor. The caller checks
            the range before applying too (check_range), so nothing of a bad answer is applied. """
        to = uds1.check_range(msg, since)
        if not self.set_cursor(partner, to, full, now):
            raise uds1.UDSError('range')
        return to

    def offered(self, partner: str) -> int:
        """ our rev up to which the partner has our changes (last offer that went out completely) """
        with self._lock:
            return self._partners.get(str(partner).upper(), {}).get('offered', 0)

    def set_offered(self, partner: str, rev_to: int, now: int = 0) -> bool:
        partner = str(partner).upper()
        if not uds1.valid_call(partner) or not isinstance(rev_to, int) or isinstance(rev_to, bool) or rev_to < 0:
            return False
        with self._lock:
            item = self._partners.setdefault(partner, {})
            item['offered'] = max(item.get('offered', 0), rev_to)
            if now:
                item['last_offer'] = int(now)                # partner list (L1): last complete offer
            self._save()
        return True

    def last_full(self, partner: str) -> int:
        """ when the last full fetch of the partner was applied, unix seconds, 0 = never (the rate brake after a
            restart) """
        with self._lock:
            return self._partners.get(str(partner).upper(), {}).get('last_full', 0)

    def served_full(self, partner: str) -> int:
        """ when we last served the partner a full sync, unix seconds, 0 = never (deliverer brake, R66 H1) """
        with self._lock:
            return self._partners.get(str(partner).upper(), {}).get('served_full', 0)

    def set_served_full(self, partner: str, now: int):
        partner = str(partner).upper()
        if not uds1.valid_call(partner) or not isinstance(now, int) or now < 0:
            return
        with self._lock:
            item = self._partners.setdefault(partner, {})
            if now:
                item['served_full'] = now
            else:
                item.pop('served_full', None)
            self._save()

    def forget_full(self, partner: str):
        """ the partner starts anew (removed by the sysop): no full brake kept; a write error is logged """
        with self._lock:
            item = self._partners.get(str(partner).upper())
            if not item or not ({'last_full', 'served_full'} & set(item)):
                return
            item.pop('last_full', None)
            item.pop('served_full', None)
            try:
                self._save()
            except OSError as ex:
                logger.error(f"User-DB sync: state not saved ({type(ex).__name__})")

    def g_sent(self, partner: str) -> dict:
        """ PRIO 122 S3a: {call: 'YYMMDD'} of field G last sent to this partner (G is not in the DB revision) """
        with self._lock:
            return dict(self._partners.get(str(partner).upper(), {}).get('g_sent', {}))

    def set_g_sent(self, partner: str, rows) -> bool:
        partner = str(partner).upper()
        if not uds1.valid_call(partner):
            return False
        with self._lock:
            item = self._partners.setdefault(partner, {})
            g = dict(item.get('g_sent', {}))
            for call, day in rows:
                g.pop(call, None)
                g[call] = day                       # newest last: the oldest go first past the limit
            while len(g) > G_SENT_MAX:
                g.pop(next(iter(g)))
            item['g_sent'] = g
            self._save()
        return True

    def mail_fresh(self, partner: str, base_ts: int, rng: str, part: str) -> bool:
        """ PRIO 122 S4, SECURITY>USERDB-61 MUSS 1: a signed UDS1 part by mail is new - its base time later than
            the last one of this partner, or the same run and a part not seen. Marks it (kept over a restart);
            a part that cannot be marked is refused (fail closed) """
        partner = str(partner).upper()
        if not uds1.valid_call(partner):
            return False
        tag = f'{rng}/{part}'[:40]
        with self._lock:
            item = self._partners.setdefault(partner, {})
            last, seen = item.get('mail_seen', [0, []])
            if base_ts < last or (base_ts == last and tag in seen):
                return False
            item['mail_seen'] = [base_ts, (seen if base_ts == last else [])[-(MAIL_SEEN_MAX - 1):] + [tag]]
            try:
                self._save()
            except OSError:
                item['mail_seen'] = [last, seen]
                return False
        return True

    def times(self, partner: str) -> dict:
        """ {last_fetch, last_offer}: unix seconds, 0 = never (partner list, L1) """
        with self._lock:
            item = self._partners.get(str(partner).upper(), {})
            return {'last_fetch': item.get('last_fetch', 0), 'last_offer': item.get('last_offer', 0)}

    def reset(self, partner: str):
        with self._lock:
            if self._partners.pop(str(partner).upper(), None) is not None:
                self._save()

    def partners(self) -> list:
        with self._lock:
            return sorted(self._partners)
