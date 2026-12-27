"""Profiles learned from own connections -> inventory table net_node_profile (PRIO 62 SP1 / 63, T1).

Released by the coordination (R40) under these conditions, all kept here:
  * only catalogue values: profile id, software family, version, prompt style, login style (no banner text, no SID
    line, no command list);
  * only from own connections: the one feeder is UserDB.note_profile_seen(..., own_conn=True), set only by the
    caller that built the connection (sketch SYSTEMPROFILE 11.8; incoming ones never feed, SECURITY>USERDB-5);
    nothing asks a station only for the inventory;
  * what was seen never decides login, password type or rights (DEV-Security, CLI>USERDB-14);
  * the inventory switch: the feed takes nothing until a running NetInventory switches it on (runtime);
  * purge like net_station (DEV-DB, last_seen);
  * software_change only after confirm_n 2: a differing observation becomes a candidate, two equal ones replace;
  * nothing of it is given out over PRP or web (no reader here besides the inventory itself).

DATENMODELL_NETZINVENTAR.md section 13. Tk-free.
"""
import re
import threading
from collections import deque

from core.net_inventory.validate import normalize_call

QUEUE_MAX = 200                 # observations between two ticks (one per own connection; more = dropped, counted)
CONFIRM_N = 2                   # equal observations before a different profile replaces the stored one
SMALL_MAX = 32767
VERSION_MAX = 24
TS_PAST_S = 7 * 86400
TS_FUTURE_S = 300
GENERIC = 'generic'
SRC = 'BAN'
ROW_KEYS = ('callsign', 'profile_id', 'sw_family', 'sw_version', 'prompt_style', 'login_style', 'confirm_n',
            'cand_key', 'cand_n', 'src', 'first_seen', 'last_seen')
_ID_RE = re.compile(r'^[a-z0-9][a-z0-9.-]{0,31}\Z')
_VERSION_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._+-]{0,23}\Z')


class ProfileFeed:
    """ Thread-safe queue from note_profile_seen (any thread) to the inventory worker. Inactive = offer() keeps
        nothing (inventory off or not started). """

    def __init__(self, maxlen: int = QUEUE_MAX):
        self._lock = threading.Lock()
        self._queue = deque()
        self._maxlen = maxlen
        self.active = False
        self.dropped = 0

    def offer(self, call, profile_id, version, ts) -> bool:
        if not self.active:
            return False
        with self._lock:
            if len(self._queue) >= self._maxlen:
                self.dropped += 1
                return False
            self._queue.append((call, profile_id, version, ts))
        return True

    def take(self) -> list:
        with self._lock:
            out = list(self._queue)
            self._queue.clear()
        return out


FEED = ProfileFeed()


def _catalog():
    from core.sysprofile import catalog as spc       # lazy: the inventory works without the profile package too
    return spc.SW_FAMILIES, spc.PROMPT_STYLES, spc.LOGIN_STYLES


def _profile_values(profile_id: str) -> tuple:
    """ (family, prompt_style, login_style) of a known profile, only values of the catalogues; '' each else. """
    try:
        from core.sysprofile.loader import by_id
        prof = by_id(profile_id)
    except Exception:           # no profile package or no file: only the id and version are kept
        prof = None
    if prof is None:
        return '', '', ''
    families, prompts, logins = _catalog()
    login = ''
    sections = getattr(prof, 'sections', None) or {}
    login_sec = sections.get('login') if hasattr(sections, 'get') else None
    if hasattr(login_sec, 'get'):           # read-only mappings (MappingProxyType) from the loader
        login = login_sec.get('style', '') or ''
    return (prof.family if prof.family in families else '',
            prof.prompt_style if prof.prompt_style in prompts else '',
            login if login in logins else '')


def observation(call, profile_id, version, ts, now) -> dict:
    """ Checked observation or None. Times outside [now - 7 d, now + 300 s] are set to now. """
    call = normalize_call(call)
    if not call or not isinstance(profile_id, str) or not _ID_RE.match(profile_id):
        return None
    version = version if isinstance(version, str) and _VERSION_RE.match(version) else ''
    try:
        ts = int(ts)
    except (TypeError, ValueError):     # bad time from the feeder: the tick time is good enough
        ts = int(now)
    if not now - TS_PAST_S <= ts <= now + TS_FUTURE_S:
        ts = int(now)
    family, prompt, login = _profile_values(profile_id)
    return dict(callsign=call, profile_id=profile_id, sw_family=family, sw_version=version, prompt_style=prompt,
                login_style=login, ts=ts)


def obs_key(row) -> str:
    return f"{row.get('profile_id') or ''} {row.get('sw_version') or ''}".strip()


def apply_observation(cur, obs):
    """ (new row, event or None) for the current row (None = unknown) and one observation. """
    ts = obs['ts']
    values = {k: obs[k] for k in ('profile_id', 'sw_family', 'sw_version', 'prompt_style', 'login_style')}
    if cur is None:
        row = dict(callsign=obs['callsign'], confirm_n=1, cand_key=None, cand_n=0, src=SRC, first_seen=ts,
                   last_seen=ts, **values)
        return row, None
    row = {k: cur.get(k) for k in ROW_KEYS}
    row['callsign'] = obs['callsign']
    row['src'] = SRC
    row['first_seen'] = min(x for x in (cur.get('first_seen'), ts) if x is not None)
    row['last_seen'] = max(x for x in (cur.get('last_seen'), ts) if x is not None)
    new_key, cur_key = obs_key(obs), obs_key(cur)
    if new_key == cur_key:
        row['confirm_n'] = min(int(cur.get('confirm_n') or 0) + 1, SMALL_MAX)
        row['cand_key'], row['cand_n'] = None, 0
        return row, None
    if obs['profile_id'] == GENERIC:
        return row, None                                # 'nothing fits' says nothing against a known profile
    if (cur.get('profile_id') or GENERIC) == GENERIC:
        row.update(values, confirm_n=1, cand_key=None, cand_n=0)
        return row, None                                # first real knowledge: no change of software
    n = int(cur.get('cand_n') or 0) + 1 if cur.get('cand_key') == new_key else 1
    if n < CONFIRM_N:
        row['cand_key'], row['cand_n'] = new_key, n
        return row, None
    row.update(values, confirm_n=n, cand_key=None, cand_n=0)
    return row, dict(ts=ts, callsign=obs['callsign'], kind='software_change', old=cur_key[:40], new=new_key[:40],
                     src=SRC)


def plan_profiles(observations, current: dict):
    """ ([rows], [events]) for observations in order; several of one call in one tick count one after another. """
    rows, events = {}, []
    for obs in observations:
        call = obs['callsign']
        row, event = apply_observation(rows.get(call, current.get(call)), obs)
        rows[call] = row
        if event:
            events.append(event)
    return list(rows.values()), events
