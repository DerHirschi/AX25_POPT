"""
Call patterns with wildcards (owner DEV-UserDB; planning SKIZZE_MH_USERDB_GUI.md section 3a/3b, user decision F6).
One syntax and one matcher for every call list: the white and black list of the station alarm and the call
block lists (per port and global). Tk-free, no config access.

Syntax
  * any number of characters, ? exactly one; no regex; case does not matter;
  * allowed characters A-Z, 0-9, '-', '*', '?'; at most one '-';
  * a pattern WITHOUT '-' is matched against the base call, so it covers every SSID ('DL*', 'MD1ABC'), like the
    global block list today; a pattern WITH '-' is matched against the full call ('*-15', 'MD1ABC-7'), a call
    without SSID counts as '-0';
  * at least one fixed character: '*', '?*', '*-*' are refused (that would be "every call", the switches do it).

Precedence: the more specific pattern wins (more fixed characters: 'DL1ABC' beats 'DL*', 'MD1ABC-7' beats
'MD1ABC'); list_verdict() puts a black and a white list together, a tie goes to the black list.

    pats = CallPatterns(['DL*', '*-15', 'MD1ABC'])
    pats.match('DL1XYZ-3')      -> 'DL*'     (the most specific pattern, None if none)
    pats.invalid                -> entries that were refused (for the settings page)
"""
import re

MAX_LEN = 16
_ALLOWED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-*?')
_FIXED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')
_CACHE_MAX = 4096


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


def specificity(pattern: str) -> int:
    """ Number of fixed characters; the higher, the more specific """
    return sum(1 for c in pattern if c != '*' and c != '?')


def _regex(pattern: str):
    return re.compile(''.join('.*' if c == '*' else '.' if c == '?' else re.escape(c) for c in pattern))


def _split(call):
    call = str(call or '').strip().upper()
    if not call:
        return '', ''
    base = call.split('-', 1)[0]
    full = call if '-' in call else call + '-0'
    return base, full


class CallPatterns:
    """ A compiled call list. Exact entries are a set lookup; wildcard patterns are tried only when there are some,
        and the result per call is cached (cleared by building a new object when the list changes). """

    def __init__(self, patterns=()):
        self.patterns = []          # valid, normalized, in input order, without duplicates
        self.invalid = []           # refused input entries
        self._exact_base = set()
        self._exact_full = set()
        self._wild = []             # (specificity, pattern, regex, on_full)
        self._cache = {}
        for raw in patterns or ():
            pat = normalize_pattern(raw)
            if pat is None:
                self.invalid.append(raw)
                continue
            if pat in self.patterns:
                continue
            self.patterns.append(pat)
            on_full = '-' in pat
            if '*' in pat or '?' in pat:
                self._wild.append((specificity(pat), pat, _regex(pat), on_full))
            elif on_full:
                self._exact_full.add(pat)
            else:
                self._exact_base.add(pat)
        self._wild.sort(key=lambda w: -w[0])

    def __bool__(self):
        return bool(self.patterns)

    def __len__(self):
        return len(self.patterns)

    @property
    def has_wildcards(self) -> bool:
        return bool(self._wild)

    def match(self, call):
        """ The most specific pattern that matches the call, or None """
        base, full = _split(call)
        if not base:
            return None
        if full in self._exact_full:
            return full
        hit = base if base in self._exact_base else None
        if not self._wild:
            return hit
        key = full
        if key in self._cache:
            wild = self._cache[key]
        else:
            wild = None
            for _spec, pat, rx, on_full in self._wild:
                if rx.fullmatch(full if on_full else base):
                    wild = pat
                    break
            if len(self._cache) >= _CACHE_MAX:
                self._cache.clear()
            self._cache[key] = wild
        if hit is None:
            return wild
        if wild is None:
            return hit
        return hit if specificity(hit) >= specificity(wild) else wild


def list_verdict(call, white: CallPatterns = None, black: CallPatterns = None):
    """ 'white', 'black' or None for a call and two lists: the more specific match wins, a tie goes to black.
        Returns (verdict, pattern). """
    w = white.match(call) if white else None
    b = black.match(call) if black else None
    if b is None and w is None:
        return None, None
    if b is None:
        return 'white', w
    if w is None or specificity(b) >= specificity(w):
        return 'black', b
    return 'white', w
