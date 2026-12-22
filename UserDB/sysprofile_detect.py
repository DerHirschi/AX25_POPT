"""
System profiles of foreign software (PRIO 62, SP1): which profile fits a remote station.

Owner DEV-UserDB. The loader (cfg/sysprofile/*.ini, core/sysprofile/) belongs to DEV-CLI (SP0); this
module only needs objects with the loader interface (USERDB>CLI, sketch planung/SYSTEMPROFILE/SKIZZE.md §11):

    profile.id            str, e.g. 'tnn-cb'
    profile.family        str, e.g. 'TNN'
    profile.depth         int, 0 = no 'extends', 1 = one parent, ...
    profile.prompt_style  str, catalog value ('' = not set)
    profile.detect        mapping key -> tuple of (op, text), keys 'banner', 'ident', 'sid', 'nr_type',
                          'version' (op 'after'); inherited rules already merged by the loader
    profile.has_versions  bool, False = the profile is meant for every version
    profile.version_matches(version: str) -> bool

Rules (sketch §4, §11.6):
* No regex from profiles. Only the plain comparisons below, text of a rule at most RULE_MAX characters,
  compared case-insensitively. Unknown operators never match.
* Input is only text of our own connection (first lines after the connect, bounded by BannerCollector)
  and facts the caller already has (station ident, SID, prompt style, NET/ROM peer type).
* The result only chooses formats. Rights, the release of a password and the binding of a prompt to the
  called station stay code (cli/cli_main/login_pw.py, cliMain._auto_login_allowed).
* Never sends anything to find out the software of the remote station.
"""
import threading
import time
from typing import Iterable, NamedTuple, Optional, Tuple

from cfg.logger_config import logger

RULE_MAX = 80               # longest text of one rule (sketch §2.1)
BANNER_MAX = 2048           # characters looked at after the connect (inventory BAN, §13.5)
BANNER_SECONDS = 10.0       # ... and only within this time
BANNER_LINES = 20           # ... and at most this many lines
VERSION_MAX = 20            # longest version string read by an 'after' rule

# points per feature (sketch §2.3); the sysop's assignment in the User-DB decides alone (UserDB.resolve_profile)
SCORE_IDENT = 60            # station ident {...} or BBS SID [...]
SCORE_BANNER = 50           # banner line
SCORE_PRIOR = 30            # confirmed earlier detection (inventory, later)
SCORE_PROMPT = 20           # prompt style
SCORE_NR_TYPE = 10          # NET/ROM peer type
SCORE_REPORT = 10           # 'sw=' of a report of that station itself
SCORE_MIN = 50              # below this the base profile applies
GENERIC_ID = 'generic'

_broken_lock = threading.Lock()
_broken_warned = set()      # profile ids already reported as broken (once per id, not per connect)
_BROKEN_MAX = 200


def _warn_broken(profile, what: str, ex: Exception):
    """ One WARNING per broken profile id (CLEANUP>USERDB-1): a profile that never applies must be seen. """
    pid = str(getattr(profile, 'id', '?'))[:40]
    with _broken_lock:
        if pid in _broken_warned or len(_broken_warned) >= _BROKEN_MAX:
            return
        _broken_warned.add(pid)
    logger.warning(f"Sysprofile: profile '{pid}' broken ({what}): {ex!r} - skipped for detection")


_OPS = ('startswith', 'contains', 'endswith', 'equals')
_VERSION_CHARS = frozenset('0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ.-_')


class DetectInput(NamedTuple):
    """ What the caller knows about the remote station on this connection. All optional. """
    banner_lines: Tuple[str, ...] = ()      # BannerCollector.lines
    ident: str = ''                         # station ident without brackets, e.g. 'PoPT-2.127'
    sid: str = ''                           # BBS SID without brackets, e.g. 'XYZ-7.0-ABFHM$'
    prompt_style: str = ''                  # catalog value found by the CLI recognisers
    nr_type: str = ''                       # NET/ROM peer type (engine.peer_software, later)
    prior_id: str = ''                      # confirmed earlier detection (inventory, later)
    report_id: str = ''                     # profile id from a report of the station itself


class DetectResult(NamedTuple):
    profile_id: str             # GENERIC_ID if nothing fits well enough
    version: str                # '' = unknown
    score: int
    reasons: Tuple[str, ...]    # e.g. ('ident', 'prompt'); 'sysop' for the User-DB assignment

    def seen_text(self) -> str:
        """ Value for Client.sys_profile_seen: '<id>' or '<id> <version>'. """
        return f"{self.profile_id} {self.version}".strip()


GENERIC_RESULT = DetectResult(GENERIC_ID, '', 0, ())


def _clip(text) -> str:
    if not isinstance(text, str):
        return ''
    return text[:BANNER_MAX]


def rule_matches(op: str, needle, text) -> bool:
    """ One plain comparison of a profile rule, case-insensitive. Empty needle never matches. """
    if not isinstance(needle, str) or not isinstance(text, str):
        return False
    if not needle or len(needle) > RULE_MAX or op not in _OPS:
        return False
    needle, text = needle.casefold(), _clip(text).casefold()
    if op == 'startswith':
        return text.startswith(needle)
    if op == 'contains':
        return needle in text
    if op == 'endswith':
        return text.endswith(needle)
    return text == needle


def read_after(needle, text) -> str:
    """ 'after' rule: the word right after needle (version), or ''. Only letters, digits and '.-_';
        a word without any digit is no version. After a '-' the version only goes on when the part up to
        the next '-' is digits only: '1.08-6' stays, the flags of a SID end it ('7.0.15-AB1FHMRX' -> '7.0.15',
        '2.127.53-0D' -> '2.127.53'), DIREWOLF>USERDB-1 F5. """
    if not isinstance(needle, str) or not isinstance(text, str):
        return ''
    if not needle or len(needle) > RULE_MAX:
        return ''
    text = _clip(text)
    pos = text.casefold().find(needle.casefold())
    if pos < 0:
        return ''
    word = []
    for ch in text[pos + len(needle):].lstrip(' '):
        if ch not in _VERSION_CHARS or len(word) >= VERSION_MAX:
            break
        word.append(ch)
    parts = ''.join(word).split('-')
    kept = [parts[0]]
    for part in parts[1:]:
        if not part.isdigit():
            break
        kept.append(part)
    word = '-'.join(kept).strip('.-_')
    return word if any(ch.isdigit() for ch in word) else ''


def _rules(profile, key: str) -> tuple:
    detect = getattr(profile, 'detect', None) or {}
    try:
        rules = detect.get(key, ()) or ()
    except AttributeError:      # detect is no mapping: the profile has no rules for key (loader checks the format)
        return ()
    return tuple(r for r in rules if isinstance(r, (tuple, list)) and len(r) == 2)


def _any_rule(profile, key: str, texts: Iterable[str]) -> bool:
    texts = [t for t in texts if t]
    return any(rule_matches(op, needle, t) for op, needle in _rules(profile, key) for t in texts)


def _version(profile, inp: DetectInput) -> str:
    for op, needle in _rules(profile, 'version'):
        if op != 'after':
            continue
        for text in (inp.ident, inp.sid) + tuple(inp.banner_lines[:BANNER_LINES]):
            ver = read_after(needle, text)
            if ver:
                return ver
    return ''


def _version_ok(profile, version: str) -> bool:
    """ A profile with a version range only applies to a known version inside it; for an unknown
        version the profile of the family without a range applies. """
    if not getattr(profile, 'has_versions', False):
        return True
    if not version:
        return False
    try:
        return bool(profile.version_matches(version))
    except Exception as ex:
        _warn_broken(profile, 'version_matches', ex)
        return False


def score_profile(profile, inp: DetectInput) -> Tuple[int, str, Tuple[str, ...]]:
    """ (points, version, reasons) of one profile; (0, '', ()) if its version range excludes it. """
    version = _version(profile, inp)
    if not _version_ok(profile, version):
        return 0, version, ()
    pid = getattr(profile, 'id', '')
    score, reasons = 0, []
    if _any_rule(profile, 'ident', (inp.ident,)) or _any_rule(profile, 'sid', (inp.sid,)):
        score += SCORE_IDENT
        reasons.append('ident')
    if _any_rule(profile, 'banner', inp.banner_lines[:BANNER_LINES]):
        score += SCORE_BANNER
        reasons.append('banner')
    if inp.prior_id and inp.prior_id == pid:
        score += SCORE_PRIOR
        reasons.append('prior')
    style = getattr(profile, 'prompt_style', '')
    if style and inp.prompt_style == style:
        score += SCORE_PROMPT
        reasons.append('prompt')
    if _any_rule(profile, 'nr_type', (inp.nr_type,)):
        score += SCORE_NR_TYPE
        reasons.append('nr_type')
    if inp.report_id and inp.report_id == pid:
        score += SCORE_REPORT
        reasons.append('report')
    return score, version, tuple(reasons)


def detect(profiles: Iterable, inp: DetectInput) -> DetectResult:
    """ Best profile for this connection. Ties: deeper profile (more specific), then id.
        Below SCORE_MIN, or with no profiles: GENERIC_RESULT. Never raises for a broken profile. """
    best, best_key = GENERIC_RESULT, None
    for profile in profiles or ():
        pid = getattr(profile, 'id', '')
        if not isinstance(pid, str) or not pid or pid == GENERIC_ID:
            continue
        try:
            score, version, reasons = score_profile(profile, inp)
        except Exception as ex:
            _warn_broken(profile, 'detect rules', ex)
            continue
        if score < SCORE_MIN:
            continue
        depth = getattr(profile, 'depth', 0)
        key = (score, depth if isinstance(depth, int) else 0, _neg_id(pid))
        if best_key is None or key > best_key:
            best, best_key = DetectResult(pid, version, score, reasons), key
    return best


def _neg_id(pid: str) -> tuple:
    """ Sort key so that the alphabetically first id wins a full tie. """
    return tuple(-ord(ch) for ch in pid)


class BannerCollector:
    """ First text of one of our own connections, bounded (BANNER_MAX characters, BANNER_SECONDS,
        BANNER_LINES lines). The CLI feeds received text; nothing is ever sent. Not thread-safe:
        one collector per connection, fed from that connection's thread. """

    def __init__(self, now=None):
        self._clock = now or time.monotonic
        self._start = self._clock()
        self._text = ''
        self.done = False

    def feed(self, text) -> bool:
        """ Adds received text; returns False once the collector is full or too old. """
        if self.done:
            return False
        if self._clock() - self._start > BANNER_SECONDS:
            self.done = True
            return False
        if isinstance(text, bytes):
            text = text.decode('cp437', errors='replace')
        if not isinstance(text, str):
            return True
        room = BANNER_MAX - len(self._text)
        self._text += text[:room]
        if len(self._text) >= BANNER_MAX or len(self._lines()) > BANNER_LINES:
            self.done = True
        return not self.done

    def _lines(self) -> list:
        return [ln.strip() for ln in self._text.replace('\r\n', '\r').replace('\n', '\r').split('\r') if ln.strip()]

    @property
    def lines(self) -> Tuple[str, ...]:
        return tuple(self._lines()[:BANNER_LINES])


def best_known(profiles: Iterable, profile_id: str) -> Optional[object]:
    """ The profile with this id, or None. """
    for profile in profiles or ():
        if getattr(profile, 'id', None) == profile_id:
            return profile
    return None
