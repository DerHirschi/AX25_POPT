""" Converse protection for the host network (PRIO 56 S3): rates, bans, filters, drop record.

Internet and radio hosts share one converse network (N103): lines of the host links are checked
here before the engine handles them, and lines to the links before they go out.

- rates: lines per window per origin host, per user (network-wide name) and per channel;
  more is dropped and counted, the link stays
- bans (sysop, stored in POPT_CFG converse 'guard'): host = lines with that origin are dropped and
  its destination is not passed on; call = muted in the network and no login here; channel = the
  channel is cut off from the host network (nothing about it in or out). Each with reason and end.
- filters: word, regex, length or control characters, per direction (from / to internet links);
  action drop or count only
- every dropped line goes into a ring buffer with time, link, origin, user, command and reason,
  never the text (user data)

Tk-free, no POPT_CFG here: the engine owns one Guard; LocalConverse configures it (cfg.converse_cfg
normalize_guard checks the values). Called under the engine lock only.
"""
import re
from collections import deque

from cfg.converse_cfg import GUARD_REGEX_TEXT, guard_defaults, normalize_guard

DROPS_MAX = 500         # entries of the drop record
RATE_KEYS_MAX = 4000    # tracked hosts + users + channels; above, old windows are pruned
# host commands that count for the rates: messages. State lines (USER, UDAT, DEST) do not, the dump of
# a new neighbour comes in one burst; their number is bounded by remote_users_max and the channel limits
RATE_CMDS = frozenset(('cmsg', 'umsg', 'invi', 'away', 'topi'))
_CTRL_RE = re.compile('[\x00-\x08\x0b-\x1f\x7f]')


def facts(cmd: str, rest: str) -> dict:
    """ What a host line is about: user, origin host, channel, text, leave. Read like the handlers
    (hostcmds) read it, without changing anything. Unknown commands: empty facts. """
    words = rest.split(' ')

    def word(i):
        return words[i] if i < len(words) else ''

    def num(i, default=None):
        m = re.match(r'^[+-]?\d+', word(i))
        return int(m.group(0)) if m else default

    def tail(i):
        return ' '.join(words[i:]) if i < len(words) else ''

    def name(i):
        return word(i).partition(':')[0].lower()[:15]

    f = {'user': '', 'host': '', 'channel': None, 'text': '', 'leave': False}
    if cmd == 'user':
        old, new = num(3, -2), num(4, -2)
        f.update(user=name(0), host=word(1).lower()[:15], text=tail(5), leave=(new == -1),
                 channel=new if new is not None and new >= 0 else (old if old is not None and old >= 0 else None))
    elif cmd == 'cmsg':
        f.update(user=name(0), channel=num(1), text=tail(2))
    elif cmd == 'umsg':
        f.update(user=name(0), text=tail(2))
    elif cmd == 'invi':
        f.update(user=name(0), channel=num(2))
    elif cmd == 'nick':                 # R80: NICK <user> <host> <newnick>; a ban on the call or host holds it too
        f.update(user=name(0), host=word(1).lower()[:15])
    elif cmd == 'away':
        f.update(user=name(0), host=word(1).lower()[:15], text=tail(3))
    elif cmd == 'topi':
        f.update(user=name(0), host=word(1).lower()[:15], channel=num(3), text=tail(4))
    elif cmd == 'mode':
        f.update(channel=num(0))
    elif cmd == 'oper':
        number = num(1)
        f.update(channel=number if number is not None and number >= 0 else None)
    elif cmd in ('udat', 'uadd'):
        f.update(user=name(0), host=word(1).lower()[:15], text=tail(2) if cmd == 'udat' else tail(4))
    elif cmd == 'dest':
        rtt = num(1, 0)
        f.update(host=word(0).lower()[:15], leave=(rtt <= 0))
    if f['channel'] is not None and not 0 <= f['channel'] <= 32767:
        f['channel'] = None
    return f


class Guard:

    def __init__(self):
        self.cfg      = guard_defaults()
        self._filters = []      # (rule dict, compiled regex or None)
        self._windows = {}      # (kind, key) -> deque of times
        self._drops   = deque(maxlen=DROPS_MAX)
        self.counts   = {'rate': 0, 'ban': 0, 'filter': 0, 'counted': 0}
        self.hits     = {}      # filter index -> matches (drop and count)

    # ------------------------------------------------------------------ settings
    def configure(self, raw):
        self.cfg = normalize_guard(raw)
        self._filters = []
        for rule in self.cfg['filters']:
            rx = None
            if rule['kind'] == 'word':
                rx = re.compile(r'(?<!\w)' + re.escape(rule['value']) + r'(?!\w)', re.IGNORECASE)
            elif rule['kind'] == 'regex':
                rx = re.compile(rule['value'], re.IGNORECASE)   # checked by normalize_guard
            self._filters.append((rule, rx))
        self.hits = {}

    def bans(self, now: float) -> list:
        """ Bans in force (copies) """
        return [dict(b) for b in self.cfg['bans'] if self._in_force(b, now)]

    @staticmethod
    def _in_force(ban: dict, now: float) -> bool:
        return ban.get('on', True) and (not ban.get('until') or ban['until'] > now)

    def banned(self, kind: str, value, now: float):
        """ The ban in force for host / call (name without SSID) / channel, else None """
        if value is None or value == '':
            return None
        value = str(value).lower()
        if kind == 'call':
            value = value.split('-')[0]
        for ban in self.cfg['bans']:
            if ban['kind'] == kind and ban['value'] == value and self._in_force(ban, now):
                return ban
        return None

    # ------------------------------------------------------------------ checks
    def check(self, direction: str, link, cmd: str, f: dict, now: float, net: bool) -> str:
        """ '' = pass, else the reason of the drop. direction 'in' (from link) or 'out' (to link);
        net: the link is an internet link. Records the drop (without text). """
        reason = self._ban_reason(f, now)
        if not reason and direction == 'in' and cmd in RATE_CMDS and not f['leave']:
            reason = self._rate_reason(f, now)
        if not reason and f['text']:
            reason = self._filter_reason(direction, f['text'], net)
        if reason:
            self._drops.append({'time': now, 'dir': direction, 'link': link.name or str(link.link_id),
                                'origin': f['host'], 'user': f['user'], 'cmd': cmd.upper(), 'reason': reason})
        return reason

    def _ban_reason(self, f: dict, now: float) -> str:
        if f['leave'] and (f['channel'] is None or self.banned('channel', f['channel'], now) is None):
            return ''                   # a leave or a lost destination makes the state smaller
        for kind, value in (('host', f['host']), ('call', f['user']), ('channel', f['channel'])):
            if self.banned(kind, value, now) is not None:
                self.counts['ban'] += 1
                return f'ban {kind}'
        return ''

    def _rate_reason(self, f: dict, now: float) -> str:
        window = float(self.cfg['rate_window'])
        for kind, key in (('host', f['host']), ('user', f['user']), ('channel', f['channel'])):
            limit = int(self.cfg['rate_' + kind])
            if not limit or key is None or key == '':
                continue
            times = self._window(kind, key, now)
            if times is None:
                continue
            while times and now - times[0] >= window:
                times.popleft()
            if len(times) >= limit:
                self.counts['rate'] += 1
                return f'rate {kind}'
        for kind, key in (('host', f['host']), ('user', f['user']), ('channel', f['channel'])):
            times = self._windows.get((kind, key))
            if times is not None:
                times.append(now)
        return ''

    def _window(self, kind: str, key, now: float):
        times = self._windows.get((kind, key))
        if times is not None:
            return times
        if len(self._windows) >= RATE_KEYS_MAX:
            window = float(self.cfg['rate_window'])
            for k in [k for k, t in self._windows.items() if not t or now - t[-1] >= window]:
                del self._windows[k]
            if len(self._windows) >= RATE_KEYS_MAX:
                return None             # too many senders at once: not tracked (the link rate holds)
        times = self._windows[(kind, key)] = deque()
        return times

    def _filter_reason(self, direction: str, text: str, net: bool) -> str:
        for i, (rule, rx) in enumerate(self._filters):
            if not rule['on'] or not self._applies(rule['dir'], direction, net):
                continue
            if rule['kind'] == 'len':
                hit = len(text) > int(rule['value'])
            elif rule['kind'] == 'ctrl':
                hit = _CTRL_RE.search(text) is not None
            elif rule['kind'] == 'regex':
                hit = rx.search(text[:GUARD_REGEX_TEXT]) is not None    # SECURITY>CONVERSE-8 SOLL-1
            else:
                hit = rx.search(text) is not None
            if not hit:
                continue
            self.hits[i] = self.hits.get(i, 0) + 1
            if rule['action'] == 'drop':
                self.counts['filter'] += 1
                return f'filter {i + 1}'
            self.counts['counted'] += 1
        return ''

    @staticmethod
    def _applies(rule_dir: str, direction: str, net: bool) -> bool:
        if rule_dir == 'all':
            return True
        if not net:
            return False
        return rule_dir == 'both' or (rule_dir == 'from_net') == (direction == 'in')

    # ------------------------------------------------------------------ record
    def drops(self, count: int = DROPS_MAX) -> list:
        """ The newest dropped lines, newest first (copies, no text) """
        return [dict(d) for d in list(self._drops)[::-1][:max(0, int(count))]]
