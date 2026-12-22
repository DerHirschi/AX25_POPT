"""
Call patterns with wildcards (owner DEV-UserDB; planning SKIZZE_MH_USERDB_GUI.md section 3a/3b, user decision F6).
One syntax and one matcher for every call list: the white and black list of the station alarm and the call
block lists (per port and global). Tk-free, no config access, no regex.

Syntax
  * any number of characters, ? exactly one; case does not matter;
  * allowed characters A-Z, 0-9, '-', '*', '?'; at most one '-'; at most MAX_LEN characters;
  * a pattern WITHOUT '-' is matched against the base call, so it covers every SSID ('DL*', 'MD1ABC'), like the
    global block list today; a pattern WITH '-' is matched against the full call ('*-15', 'MD1ABC-7'), a call
    without SSID counts as '-0';
  * at least one fixed character: '*', '?*', '*-*' are refused (that would be "every call", the switches do it).
    Fewer than BROAD_BELOW fixed characters is allowed, but is_broad() tells the settings page/CLI to ask first.

Precedence (DEV-Security): an exact entry beats every wildcard pattern; among patterns the more specific one wins
(more fixed characters: 'DL1AB*' beats 'DL*'). list_verdict() puts a white and a black list together the same way,
a tie goes to the black list.

Protected calls (DEV-Security, SECURITY>USERDB-15): a wildcard pattern never hits a protected call (own calls,
the protection list), so 'MD*' can not lock out the sysop or cut a neighbour node. The base call counts: protecting
'MD1ABC-3' protects every SSID of MD1ABC. An exact entry still hits, as today.

    pats = CallPatterns(['DL*', '*-15', 'MD1ABC'], protected=own_calls)
    pats.match('DL1XYZ-3')      -> 'DL*'     (None if nothing matches)
    pats.invalid                -> refused entries (syntax, or more than MAX_WILDCARDS patterns)
"""
MAX_LEN = 10
MAX_WILDCARDS = 200
MAX_CALL_LEN = 12           # longer input is no call (AX.25: 9): nothing matches, nothing cached
BROAD_BELOW = 3
_ALLOWED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-*?')
_FIXED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')
_CACHE_MAX = 1024


def normalize_pattern(text):
    """ Pattern as stored (upper case, stripped), or None if it is not a valid pattern """
    if not isinstance(text, str):
        return None
    pat = text.strip().upper()
    if not pat or len(pat) > MAX_LEN or not set(pat) <= _ALLOWED or pat.count('-') > 1:
        return None
    if '-' in pat:
        base, ssid = pat.split('-')
        if not base or not ssid:
            return None
    if not any(c in _FIXED for c in pat):
        return None
    return pat


def is_wildcard(pattern: str) -> bool:
    return '*' in pattern or '?' in pattern


def specificity(pattern: str) -> int:
    """ Number of fixed characters; the higher, the more specific """
    return sum(1 for c in pattern if c != '*' and c != '?')


def is_broad(pattern: str) -> bool:
    """ A valid wildcard pattern with few fixed characters ('D*'): the settings page and the CLI ask first """
    return is_wildcard(pattern) and specificity(pattern) < BROAD_BELOW


def _rank(pattern: str):
    return (not is_wildcard(pattern), specificity(pattern))


def wildcard_match(pattern: str, text: str) -> bool:
    """ '*'/'?' match without regex, O(len(pattern) * len(text)) in the worst case, no backtracking blow-up """
    p = t = 0
    star = -1
    mark = 0
    while t < len(text):
        if p < len(pattern) and (pattern[p] == '?' or pattern[p] == text[t]):
            p += 1
            t += 1
        elif p < len(pattern) and pattern[p] == '*':
            star, mark = p, t
            p += 1
        elif star >= 0:
            p = star + 1
            mark += 1
            t = mark
        else:
            return False
    while p < len(pattern) and pattern[p] == '*':
        p += 1
    return p == len(pattern)


def _split(call):
    if not isinstance(call, str):
        return '', ''
    call = call.strip().upper()
    if not call or len(call) > MAX_CALL_LEN:
        return '', ''
    base = call.split('-', 1)[0]
    full = call if '-' in call else call + '-0'
    return base, full


class CallPatterns:
    """ A compiled call list. Exact entries are a set lookup; wildcard patterns are tried only when there are some,
        and the result per call is cached (bounded; build a new object when the list changes). """

    def __init__(self, patterns=(), protected=()):
        self.patterns = []          # valid, normalized, in input order, without duplicates
        self.invalid = []           # refused input entries
        self._exact_base = set()
        self._exact_full = set()
        self._wild = []             # (pattern, on_full), most specific first
        self._cache = {}
        self._protected = frozenset(b for b, _f in map(_split, protected or ()) if b)
        for raw in patterns or ():
            pat = normalize_pattern(raw)
            if pat is None:
                self.invalid.append(raw)
                continue
            if pat in self.patterns:
                continue
            if is_wildcard(pat):
                if len(self._wild) >= MAX_WILDCARDS:
                    self.invalid.append(raw)
                    continue
                self._wild.append((pat, '-' in pat))
            elif '-' in pat:
                self._exact_full.add(pat)
            else:
                self._exact_base.add(pat)
            self.patterns.append(pat)
        self._wild.sort(key=lambda w: -specificity(w[0]))

    def __bool__(self):
        return bool(self.patterns)

    def __len__(self):
        return len(self.patterns)

    @property
    def has_wildcards(self) -> bool:
        return bool(self._wild)

    def match(self, call):
        """ The best entry for the call (exact first, then the most specific pattern), or None """
        base, full = _split(call)
        if not base:
            return None
        if full in self._exact_full:
            return full
        if base in self._exact_base:
            return base
        if not self._wild or base in self._protected:
            return None
        if full in self._cache:
            return self._cache[full]
        hit = None
        for pat, on_full in self._wild:
            if wildcard_match(pat, full if on_full else base):
                hit = pat
                break
        if len(self._cache) >= _CACHE_MAX:
            self._cache.clear()
        self._cache[full] = hit
        return hit


def list_verdict(call, white: CallPatterns = None, black: CallPatterns = None):
    """ ('white' | 'black' | None, entry) for a call and two lists: an exact entry beats a pattern, then the more
        specific pattern wins, a tie goes to black. """
    w = white.match(call) if white else None
    b = black.match(call) if black else None
    if b is None and w is None:
        return None, None
    if b is None:
        return 'white', w
    if w is None or _rank(b) >= _rank(w):
        return 'black', b
    return 'white', w
