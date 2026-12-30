"""
PoPT security: notices with acknowledgement (Security Center C2).

A notice stays until a person has seen it: alerts of the rules, hints of the setup check (C3) and
notices of other areas (sec.notice). Each notice is open, seen or done. The same notice again (same
key) is counted instead of doubled; if it was seen or done, it is open again - something new happened.
Seen and done notices are forgotten KEEP_DAYS after they were acknowledged (the audit keeps who did it
for 360 days). At most MAX_NOTICES: done ones go first, then seen ones, then the oldest open ones.

Stored in data/security/notices.json by the engine. P164 S3c (M9, SD card): the same notice again only counts up;
the file is written at most every effective('stat_flush_s') (cfg/sd_mode.py: 600 s in the SD mode, 60 s normal),
at once only when `urgent` - a new notice, or one opened again or raised, of severity warn or higher. The engine
writes it at the stop too. Thread-safe: add() is called from any thread (the API), the rest from the worker or the
admin runner.
"""
import threading

SEVERITIES = ('info', 'warn', 'alarm')
STATES = ('open', 'seen', 'done')
MAX_NOTICES = 500
KEEP_DAYS = 30
TEXT_LEN = 300
ARGS_MAX = 12
URGENT_FROM = SEVERITIES.index('warn')     # P164 S3c: from this severity a new notice is written at once


def _clean_args(args) -> dict:
    out = {}
    for key, val in list((args or {}).items())[:ARGS_MAX]:
        if not isinstance(val, (bool, int, float)) and val is not None:
            val = str(val)[:120]
        out[str(key)[:32]] = val
    return out


class Notices:
    def __init__(self, clock, keep_days: int = KEEP_DAYS, max_notices: int = MAX_NOTICES):
        self._clock = clock
        self._lock = threading.Lock()
        self._items = {}            # id -> notice
        self._by_key = {}           # dedup key -> id
        self._next = 1
        self.keep_days = keep_days
        self.max_notices = max_notices
        self.dirty = False
        self.urgent = False         # P164 S3c: a change the file should get at once (see the module doc)
        self.generation = 0

    # ------------------------------------------------------------------ write
    def add(self, area: str, kind: str, text: str = '', text_key: str = '', args=None, severity: str = 'warn',
            ref: str = '', key: str = '') -> int:
        """ New notice or one more of the same (key, default area|kind|text_key|ref). Returns its id. """
        now = self._clock()
        severity = severity if severity in SEVERITIES else 'warn'
        area, kind, ref = str(area)[:32], str(kind)[:40], str(ref or '')[:80]
        key = str(key or f'{area}|{kind}|{text_key}|{ref}')[:200]
        with self._lock:
            nid = self._by_key.get(key)
            ent = self._items.get(nid) if nid else None
            urgent = SEVERITIES.index(severity) >= URGENT_FROM
            if ent is not None:
                raised = SEVERITIES.index(severity) > SEVERITIES.index(ent['severity'])
                urgent = urgent and (raised or ent['state'] != 'open')     # counting up an open one: not urgent
                ent['count'] += 1
                ent['last'] = now
                ent['args'] = _clean_args(args) or ent['args']
                if text:
                    ent['text'] = str(text)[:TEXT_LEN]
                if SEVERITIES.index(severity) > SEVERITIES.index(ent['severity']):
                    ent['severity'] = severity
                if ent['state'] != 'open':
                    ent.update(state='open', state_t=now, state_by='')
            else:
                nid = self._next
                self._next += 1
                ent = {'id': nid, 'key': key, 'area': area, 'kind': kind, 'text': str(text or '')[:TEXT_LEN],
                       'text_key': str(text_key or '')[:64], 'args': _clean_args(args), 'severity': severity,
                       'ref': ref, 'first': now, 'last': now, 'count': 1, 'state': 'open', 'state_t': now,
                       'state_by': ''}
                self._items[nid] = ent
                self._by_key[key] = nid
                self._trim()
            self.dirty = True
            self.urgent = self.urgent or urgent
            self.generation += 1
            return nid

    def set_state(self, ids, state: str, who: str = '') -> list:
        """ Acknowledge: ids -> 'seen' or 'done' ('open' undoes it). Returns the ids that changed. """
        if state not in STATES:
            return []
        now = self._clock()
        done = []
        with self._lock:
            for nid in ids:
                ent = self._items.get(int(nid)) if str(nid).lstrip('-').isdigit() else None
                if ent is None or ent['state'] == state:
                    continue
                ent.update(state=state, state_t=now, state_by=str(who or '')[:40])
                done.append(ent['id'])
            if done:
                self.dirty = True
                self.generation += 1
        return done

    def close_missing(self, area: str, present, who: str = '') -> list:
        """ Notices of `area` whose key is not in `present` are done (the setup check found no more). """
        now = self._clock()
        present = set(present)
        done = []
        with self._lock:
            for ent in self._items.values():
                if ent['area'] == area and ent['state'] != 'done' and ent['key'] not in present:
                    ent.update(state='done', state_t=now, state_by=str(who)[:40])
                    done.append(ent['id'])
            if done:
                self.dirty = True
                self.generation += 1
        return done

    def prune(self) -> int:
        """ Forget acknowledged notices older than keep_days. Returns how many went. """
        limit = self._clock() - self.keep_days * 86400
        with self._lock:
            old = [nid for nid, ent in self._items.items() if ent['state'] != 'open' and ent['state_t'] < limit]
            for nid in old:
                self._drop(nid)
            if old:
                self.dirty = True
                self.generation += 1
            return len(old)

    def _drop(self, nid):
        ent = self._items.pop(nid)
        if self._by_key.get(ent['key']) == nid:
            del self._by_key[ent['key']]

    def _trim(self):
        excess = len(self._items) - self.max_notices
        if excess <= 0:
            return
        order = sorted(self._items.values(), key=lambda e: (STATES.index(e['state']) * -1, e['last']))
        for ent in order[:excess]:
            self._drop(ent['id'])

    # ------------------------------------------------------------------ read
    def get(self, nid):
        with self._lock:
            ent = self._items.get(nid)
            return dict(ent, args=dict(ent['args'])) if ent else None

    def list(self, states=STATES, limit: int = 200) -> list:
        """ Newest first (by last occurrence). """
        with self._lock:
            items = [dict(e, args=dict(e['args'])) for e in self._items.values() if e['state'] in states]
        items.sort(key=lambda e: -e['last'])
        return items[:limit]

    def count(self, state: str = 'open') -> int:
        with self._lock:
            return sum(1 for e in self._items.values() if e['state'] == state)

    def open_counts(self) -> tuple:
        """ (open, open with severity alarm) in one pass. """
        with self._lock:
            open_n = alarm_n = 0
            for e in self._items.values():
                if e['state'] == 'open':
                    open_n += 1
                    alarm_n += e['severity'] == 'alarm'
        return open_n, alarm_n

    def __len__(self):
        return len(self._items)

    # ------------------------------------------------------------------ file
    def to_dict(self) -> dict:
        with self._lock:
            return {'next': self._next, 'items': [dict(e) for e in self._items.values()]}

    def load_dict(self, data: dict):
        with self._lock:
            self._items, self._by_key = {}, {}
            for ent in (data or {}).get('items') or []:
                try:
                    nid = int(ent['id'])
                    ent = dict(ent, id=nid, count=int(ent.get('count', 1)), first=float(ent.get('first', 0)),
                               last=float(ent.get('last', 0)), state_t=float(ent.get('state_t', 0)),
                               args=_clean_args(ent.get('args')))
                    if ent.get('state') not in STATES or ent.get('severity') not in SEVERITIES:
                        continue
                    ent.setdefault('key', f"{ent.get('area')}|{ent.get('kind')}|{ent.get('text_key')}|{ent.get('ref')}")
                    for field in ('area', 'kind', 'text', 'text_key', 'ref', 'state_by'):
                        ent[field] = str(ent.get(field) or '')
                except (KeyError, TypeError, ValueError):
                    continue
                self._items[nid] = ent
                self._by_key[ent['key']] = nid
            self._next = max([int((data or {}).get('next', 1) or 1)] + [n + 1 for n in self._items])
            self._trim()
            self.dirty = False
            self.urgent = False
            self.generation += 1
