"""
Loader of the system profiles of foreign software (PRIO 62 SP0, owner DEV-CLI; sketch
planung/SYSTEMPROFILE/SKIZZE.md §2.1, §2.2, §11.2, interface §11.8 / USERDB>CLI-8, CLI>USERDB).

    cfg/sysprofile/<id>.ini            shipped with PoPT (versioned, no user data)
    data/userdata/sysprofile/<id>.ini  the sysop's own profiles and overrides (local only)

    load_profiles() -> tuple of Profile (generic first, then by id), by_id(id) -> Profile or None

Format (cfg/sysprofile/README.txt): INI read with configparser, UTF-8, comments only as whole lines
(# or ;), no interpolation, no comment at the end of a line. Values at most VALUE_MAX characters.
* [profile] format = 1 is required in every shipped file and in an override with a new id; a higher
  number is refused (the file is skipped, the profile of the family or generic applies).
* extends = <id>: everything is inherited, the child replaces single keys (also in [detect]: a key of
  the child replaces the rules of the parent for that key, an empty key switches them off). At most
  MAX_DEPTH levels, no loops.
* An override with the id of a shipped profile replaces it key by key; a new id adds a profile.
* [detect]: one rule per line, more lines as indented continuation lines:
      banner = startswith "SOME-NODE"
               contains "NODE"
  op is startswith/contains/endswith/equals, for version only after. Text in double quotes when it
  has blanks. Invalid lines are dropped.
* versions = >=1.79, <1.80 (operators >=, <, ==; numbers and letters, e.g. 1.79cb07, 6.0.25).
* Catalog keys (core/sysprofile/catalog.py): a value outside the catalog is dropped.
* Other values: one line, a pair of double quotes around the value is removed ("Ok", "x y ").

Never raises to the caller: a broken file is skipped with one WARNING per file and change, a broken
profile falls out, generic is always there (built in if cfg/sysprofile/generic.ini is broken). The
profiles are reloaded without restart: the file times are checked at most every CHECK_INTERVAL seconds;
the tuple is replaced as a whole, objects of an older tuple stay valid (thread safe).
Profiles only describe forms. Rights, passwords and the check that a prompt belongs to the called station
stay code (sketch §4).
"""
import configparser
import logging
import os
import re
import threading
import time
from types import MappingProxyType
from typing import Mapping, NamedTuple, Optional, Tuple

from cfg.constant import CFG_data_path, CFG_usertxt_path
from cfg.logger_config import logger
from core.sysprofile import catalog as cat

GENERIC_ID = 'generic'
VALUE_MAX = 80                  # characters of one value (one rule line in [detect])
MAX_DEPTH = 3                   # levels of 'extends'
FILE_MAX = 64 * 1024            # bytes of one profile file
CHECK_INTERVAL = 10.0           # seconds between two checks of the file times

SHIPPED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                           'cfg', 'sysprofile')
OVERRIDE_DIR = os.path.join(CFG_data_path, CFG_usertxt_path, 'sysprofile')

_ID_RE = re.compile(r'^[a-z0-9][a-z0-9.-]{0,31}\Z')
_VERSION_SPEC_RE = re.compile(r'^(>=|<|==)\s*([0-9][0-9A-Za-z.\-_]{0,23})\Z')
_VERSION_TOKEN_RE = re.compile(r'[0-9]+|[a-z]+')
_EMPTY = MappingProxyType({})


def valid_id(value) -> bool:
    """ Id of a profile = file name without .ini (same rule as UserDB valid_profile_id) """
    return isinstance(value, str) and bool(_ID_RE.match(value))


def version_key(version: str) -> tuple:
    """ Comparable key of a version: numbers as numbers, letters as text, '1.79' < '1.79cb07' < '1.80'.
        () when the text has no digit. """
    text = str(version or '').strip().lower()
    if not any(ch.isdigit() for ch in text):
        return ()
    return tuple((0, int(tok)) if tok.isdigit() else (1, tok) for tok in _VERSION_TOKEN_RE.findall(text))


def parse_versions(spec: str) -> Optional[tuple]:
    """ '>=1.79, <1.80' -> ((op, key, text), ...); () for an empty spec; None if it is invalid """
    spec = str(spec or '').strip()
    if not spec:
        return ()
    out = []
    for part in spec.split(','):
        match = _VERSION_SPEC_RE.match(part.strip())
        if not match:
            return None
        key = version_key(match.group(2))
        if not key:
            return None
        out.append((match.group(1), key, match.group(2)))
    return tuple(out)


def parse_rule(line: str, key: str) -> Optional[tuple]:
    """ 'startswith "TEXT"' -> ('startswith', 'TEXT'); None for an invalid line """
    parts = str(line or '').strip().split(None, 1)
    if len(parts) != 2:
        return None
    op, text = parts[0].lower(), parts[1].strip()
    if op not in (cat.VERSION_OPS if key == 'version' else cat.DETECT_OPS):
        return None
    if text.startswith('"'):
        if len(text) < 2 or not text.endswith('"') or '"' in text[1:-1]:
            return None
        text = text[1:-1]
    elif '"' in text or len(text.split()) != 1:
        return None                     # without quotes only one word (no hidden comment at the end)
    if not text.strip() or len(text) > VALUE_MAX:
        return None
    return op, text


class Profile(NamedTuple):
    """ One resolved system profile (inheritance and overrides applied). Immutable. """
    id: str
    name: str
    family: str                             # catalog SW_FAMILIES, '' = not set
    role: str                               # catalog ROLES, '' = not set
    depth: int                              # levels of 'extends', 0 = none
    extends: str                            # id of the parent, '' = none
    prompt_style: str                       # catalog PROMPT_STYLES, '' = not set
    detect: Mapping                         # key -> ((op, text), ...)
    has_versions: bool
    versions: tuple                         # ((op, key, text), ...)
    source: str                             # 'cfg', 'userdata' (own or override) or 'builtin'
    sections: Mapping                       # section -> {key: value}, all values after the checks

    def version_matches(self, version: str) -> bool:
        """ True without a version range; with one only for a readable version inside it """
        if not self.versions:
            return True
        key = version_key(version)
        if not key:
            return False
        for op, bound, _text in self.versions:
            if op == '>=' and not key >= bound:
                return False
            if op == '<' and not key < bound:
                return False
            if op == '==' and key != bound:
                return False
        return True

    def get(self, section: str, key: str, default: str = '') -> str:
        """ Value of [section] key after inheritance and checks, default if not set """
        return self.sections.get(section, _EMPTY).get(key, default)

    def section(self, section: str) -> Mapping:
        return self.sections.get(section, _EMPTY)


BUILTIN_GENERIC = Profile(GENERIC_ID, 'Generic', '', '', 0, '', '', MappingProxyType({}), False, (), 'builtin',
                          MappingProxyType({'profile': MappingProxyType({'format': str(cat.FORMAT_VERSION)})}))


class ProfileStore:
    """ The profiles of one shipped and one override directory, reloaded when a file changes """

    def __init__(self, shipped_dir: str = SHIPPED_DIR, override_dir: str = OVERRIDE_DIR,
                 check_interval: float = CHECK_INTERVAL, clock=time.monotonic):
        self._dirs = (('cfg', shipped_dir), ('userdata', override_dir))
        self._interval = check_interval
        self._clock = clock
        self._lock = threading.Lock()
        self._profiles = (BUILTIN_GENERIC,)
        self._by_id = {GENERIC_ID: BUILTIN_GENERIC}
        self._signature = None
        self._checked = None
        self._warned = set()

    # ------------------------------------------------------------------ public
    def profiles(self) -> tuple:
        with self._lock:
            now = self._clock()
            if self._checked is None or now - self._checked >= self._interval:
                self._checked = now
                signature = self._scan()
                if signature != self._signature:
                    self._signature = signature
                    self._profiles = self._load(signature)
                    self._by_id = {p.id: p for p in self._profiles}
            return self._profiles

    def by_id(self, profile_id: str) -> Optional[Profile]:
        self.profiles()
        return self._by_id.get(profile_id)

    # ------------------------------------------------------------------ files
    def _scan(self) -> tuple:
        out = []
        for source, path in self._dirs:
            try:
                names = sorted(n for n in os.listdir(path) if n.endswith('.ini'))
            except OSError:
                continue
            for name in names:
                full = os.path.join(path, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                out.append((source, full, st.st_mtime_ns, st.st_size))
        return tuple(out)

    def _warn(self, path: str, stamp, text: str):
        key = (path, stamp, text)
        if key not in self._warned:
            self._warned.add(key)
            logger.warning(f'System profile {os.path.basename(path)}: {text}')

    def _read(self, path: str, stamp, size: int) -> Optional[dict]:
        """ {section: {key: raw value}} of one file, None if it cannot be read """
        if size > FILE_MAX:
            self._warn(path, stamp, f'larger than {FILE_MAX} bytes, skipped')
            return None
        parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=None,
                                           comment_prefixes=('#', ';'), strict=True,
                                           empty_lines_in_values=False, default_section='\x00')
        try:
            with open(path, encoding='utf-8') as f:
                parser.read_file(f)
        except (OSError, UnicodeError, configparser.Error) as ex:
            self._warn(path, stamp, f'not readable ({type(ex).__name__}), skipped')
            return None
        raw = {}
        for section in parser.sections():
            name = section.strip().lower()
            if name not in cat.SECTIONS:
                self._warn(path, stamp, f'unknown section [{name}] ignored')
                continue
            raw[name] = {key: value.strip() for key, value in parser.items(section)}
        return raw

    def _format_ok(self, path: str, stamp, raw: dict, required: bool) -> bool:
        value = raw.get('profile', {}).get('format', '')
        if not value:
            if required:
                self._warn(path, stamp, 'no [profile] format, skipped')
            return not required
        if not value.isdigit():
            self._warn(path, stamp, 'format is no number, skipped')
            return False
        if int(value) > cat.FORMAT_VERSION:
            self._warn(path, stamp, f'format {value} is newer than {cat.FORMAT_VERSION}, skipped')
            return False
        return True

    # ------------------------------------------------------------------ resolve
    def _load(self, signature: tuple) -> tuple:
        files = {}                  # id -> [(source, path, stamp, raw)], shipped first
        for source, path, mtime, size in signature:
            pid = os.path.basename(path)[:-4]
            stamp = (mtime, size)
            if not valid_id(pid):
                self._warn(path, stamp, 'file name is no valid profile id, skipped')
                continue
            raw = self._read(path, stamp, size)
            if raw is None:
                continue
            shipped = pid in files and files[pid][0][0] == 'cfg'
            if not self._format_ok(path, stamp, raw, required=(source == 'cfg' or not shipped)):
                continue
            files.setdefault(pid, []).append((source, path, stamp, raw))
        merged = {}                 # id -> (source, path, stamp, raw with the override applied)
        for pid, parts in files.items():
            raw = {}
            for _source, _path, _stamp, part in parts:
                for section, values in part.items():
                    raw.setdefault(section, {}).update(values)
            source, path, stamp, _raw = parts[-1]
            merged[pid] = (source, path, stamp, raw)
        resolved = {}
        for pid in sorted(merged):
            profile = self._resolve(pid, merged, resolved, ())
            if profile is not None:
                resolved[pid] = profile
        generic = resolved.pop(GENERIC_ID, None) or BUILTIN_GENERIC
        return (generic,) + tuple(resolved[pid] for pid in sorted(resolved))

    def _resolve(self, pid: str, merged: dict, done: dict, chain: tuple) -> Optional[Profile]:
        if pid in done:
            return done[pid]
        source, path, stamp, raw = merged[pid]
        parent_id = raw.get('profile', {}).get('extends', '').strip().lower()
        sections = {}
        depth = 0
        if parent_id:
            if parent_id == pid or parent_id in chain:
                self._warn(path, stamp, 'extends forms a loop, skipped')
                return None
            if parent_id not in merged:
                self._warn(path, stamp, f'extends unknown profile {parent_id}, skipped')
                return None
            parent = self._resolve(parent_id, merged, done, chain + (pid,))
            if parent is None:
                self._warn(path, stamp, f'parent {parent_id} is broken, skipped')
                return None
            if parent.depth + 1 > MAX_DEPTH:
                self._warn(path, stamp, f'more than {MAX_DEPTH} levels of extends, skipped')
                return None
            depth = parent.depth + 1
            sections = {name: dict(values) for name, values in parent.sections.items()}
            done.setdefault(parent_id, parent)
        for name, values in raw.items():
            sections.setdefault(name, {}).update(values)
        return self._build(pid, source, path, stamp, sections, depth, parent_id)

    def _build(self, pid, source, path, stamp, sections: dict, depth: int, parent_id: str) -> Optional[Profile]:
        clean = {}
        detect = {}
        for name, values in sections.items():
            out = {}
            for key, value in values.items():
                if name == 'detect':
                    if key not in cat.DETECT_KEYS:
                        self._warn(path, stamp, f'unknown [detect] key {key} ignored')
                        continue
                    rules = []
                    for line in value.splitlines():
                        if not line.strip():
                            continue
                        rule = parse_rule(line, key)
                        if rule is None:
                            self._warn(path, stamp, f'invalid [detect] {key} rule ignored')
                        else:
                            rules.append(rule)
                    if rules:
                        detect[key] = tuple(rules)
                    out[key] = value
                    continue
                if len(value) >= 2 and value[0] == value[-1] == '"' and '"' not in value[1:-1]:
                    value = value[1:-1]         # "text with blanks" -> text with blanks
                if '\n' in value or len(value) > VALUE_MAX:
                    self._warn(path, stamp, f'[{name}] {key}: more than one line or {VALUE_MAX} characters, ignored')
                    continue
                allowed = cat.CATALOG_KEYS.get((name, key))
                if allowed is not None and value:
                    value = value.upper() if (name, key) in (('profile', 'family'), ('profile', 'role'),
                                                             ('prompt', 'line_end')) else value.lower()
                    if value not in allowed:
                        self._warn(path, stamp, f'[{name}] {key}: value not in the catalog, ignored')
                        continue
                out[key] = value
            clean[name] = MappingProxyType(out)
        head = clean.get('profile', _EMPTY)
        versions = parse_versions(head.get('versions', ''))
        if versions is None:
            self._warn(path, stamp, 'invalid versions, skipped')
            return None
        return Profile(
            id=pid, name=head.get('name', '') or pid, family=head.get('family', ''), role=head.get('role', ''),
            depth=depth, extends=parent_id, prompt_style=clean.get('prompt', _EMPTY).get('style', ''),
            detect=MappingProxyType(detect), has_versions=bool(versions), versions=versions, source=source,
            sections=MappingProxyType(clean))


_STORE = ProfileStore()


def load_profiles() -> Tuple[Profile, ...]:
    """ All profiles: shipped and overrides, generic always first """
    try:
        return _STORE.profiles()
    except Exception as ex:             # never break a connection because of a profile file
        logger.log(logging.ERROR, f'System profiles not loadable: {ex}')
        return (BUILTIN_GENERIC,)


def by_id(profile_id: str) -> Optional[Profile]:
    try:
        return _STORE.by_id(profile_id)
    except Exception as ex:
        logger.log(logging.ERROR, f'System profiles not loadable: {ex}')
        return BUILTIN_GENERIC if profile_id == GENERIC_ID else None
