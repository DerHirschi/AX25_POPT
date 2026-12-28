"""
Language packs (PRIO 134, spec doc/specs/sprachpakete.md): discovery and loading. Stage S0: not yet wired into
get_strTab; the string tables move in the text-freeze round.

A pack is a folder <root>/<code>/ of DATA files, never code: PoPT does not import them. Each file holds exactly
one assignment of a dict literal, in Python notation so translators get the usual escapes:

    _info.lang      INFO = {'code': 'nl', 'name': 'Nederlands', 'flag': 'NL', 'index': 2}
    <area>.lang     TEXTS = {'key': 'text', 'other_key': None, ...}

parse_data() reads that with ast and accepts only that shape (str keys, str/None values, plus int for 'index'):
no call, no name, no operator, no import is ever evaluated, so a pack from outside cannot run code. Anything
else, a file too big or too many keys: the file is refused (the whole pack if it is _info.lang), one log line.

    discover(root)      -> ({index: PackInfo}, [(folder, reason)])     only _info.lang is read
    load_texts(info)    -> {key: text}                                  all area files of the pack
    LangStore(root)     lazy per language, thread safe; text(key, index) with the fallback chosen -> EN -> DE;
                        a text whose placeholders differ from EN is not used (fail-closed)
"""
import ast
import io
import os
import re
import stat
import string
import threading
import tokenize
from collections import namedtuple

from cfg.logger_config import logger

LOG_TAG = 'Lang: '
INFO_FILE = '_info.lang'
EXT = '.lang'
FILE_MAX = 1024 * 1024              # bytes per file (largest area today ~70 KB EN)
KEYS_MAX = 50000                    # keys per file
TEXT_MAX = 20000                    # characters per text
EN, DE = 1, 0                       # fallback order after the chosen language (decision R75)
FALLBACK = (EN, DE)
INDEX_MAX = 999
PACKS_MAX = 200                     # folders looked at in discover()
_TOK_OK = {tokenize.NAME, tokenize.OP, tokenize.STRING, tokenize.NUMBER, tokenize.NL, tokenize.NEWLINE,
           tokenize.COMMENT, tokenize.ENCODING, tokenize.ENDMARKER}
_OP_OK = {'=', '{', '}', ':', ','}
# C0 except \t \n \r, DEL, C1, bidi controls: refused in texts (they reach terminals over the air and Tk)
_BAD_CHARS = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
_DOLLAR = re.compile(r'\$[A-Za-z_]\w*')
_PERCENT = re.compile(r'%[-+ #0]*\d*(?:\.\d+)?[sdifxXr%]')

_CODE = re.compile(r'^[a-z]{2,3}\Z')
_KEY = re.compile(r'^[\w.\-]{1,80}\Z')    # \w: Unicode letters too (Port_gelöscht)
_AREA = re.compile(r'^[a-z0-9_]{1,40}\Z')
_FLAG = re.compile(r'^[A-Z]{2}\Z')
_INFO_FIELDS = {'code': str, 'name': str, 'flag': str, 'index': int}

PackInfo = namedtuple('PackInfo', 'code name flag index path')


class PackError(ValueError):
    pass


def parse_data(source: str, var: str) -> dict:
    """ the dict of the one assignment '<var> = {...}'; PackError for anything else. Nothing is evaluated: only
    ast nodes of the allowed shape are read """
    if len(source) > FILE_MAX:
        raise PackError('file too big')
    try:
        _prefilter(source, var)
        tree = ast.parse(source, mode='exec')
    except PackError:
        raise
    except (SyntaxError, ValueError, RecursionError, MemoryError, tokenize.TokenError) as ex:
        raise PackError(f'not readable ({type(ex).__name__})')
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assign):
        raise PackError(f'exactly one assignment {var} = {{...}} expected')
    node = tree.body[0]
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name) or node.targets[0].id != var:
        raise PackError(f'the assignment must be {var} = {{...}}')
    if not isinstance(node.value, ast.Dict):
        raise PackError('a dict literal expected')
    if len(node.value.keys) > KEYS_MAX:
        raise PackError('too many keys')
    out = {}
    for k, v in zip(node.value.keys, node.value.values):
        key = _const(k)
        if not isinstance(key, str) or not _KEY.match(key):
            raise PackError('a key must be a short text of letters, digits, _ . -')
        if key in out:
            raise PackError(f'key {key!r} twice')
        value = _const(v)
        if value is not None and not isinstance(value, (str, int)) or isinstance(value, bool):
            raise PackError(f'{key}: text or None expected')
        if isinstance(value, str) and len(value) > TEXT_MAX:
            raise PackError(f'{key}: text too long')
        if isinstance(value, str) and _BAD_CHARS.search(value):
            logger.warning(LOG_TAG + f'{key!r}: control or bidi character, text not used')
            value = None        # Security SOLL 2: this text falls back to EN, the rest of the file stays
        out[key] = value
    return out


def _prefilter(source: str, var: str):
    """ linear check before ast.parse builds a tree (Security SOLL 1): only 'var', None, '= { } : ,', strings
    and numbers, one brace level; anything else is refused without a tree """
    names, depth = 0, 0
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type not in _TOK_OK:
            raise PackError('only a dict of texts is allowed')
        if tok.type == tokenize.NAME:
            if tok.string == 'None' and names:
                continue                # the only name allowed as a value
            names += 1
            if tok.string != var or names > 1:
                raise PackError(f'exactly one assignment {var} = {{...}} expected')
        elif tok.type == tokenize.OP:
            if tok.string not in _OP_OK:
                raise PackError('only a dict of texts is allowed')
            depth += {'{': 1, '}': -1}.get(tok.string, 0)
            if depth > 1:
                raise PackError('only a dict of texts is allowed')
        elif tok.type == tokenize.STRING and tok.string.lstrip('rRuU')[:1] not in ('"', "'"):
            raise PackError('only plain strings are allowed')       # no f-, b- prefixes


def signature(text):
    """ the placeholders of a text: str.format fields (name, conversion, format spec) in order, $vars and
    %-specs; None if the format part does not parse (refused then) """
    if not isinstance(text, str):
        return ()
    try:
        fields = tuple((f, c, spec) for _, f, spec, c in string.Formatter().parse(text) if f is not None)
    except ValueError:
        return None
    return fields, tuple(sorted(_DOLLAR.findall(text))), tuple(_PERCENT.findall(text))


def _const(node):
    """ the value of a str/int/None constant, also implicitly joined strings ('a' 'b' is one Constant); anything
    else -> a marker that no check accepts """
    if isinstance(node, ast.Constant) and (node.value is None or type(node.value) in (str, int)):
        return node.value
    return _Refused


class _Refused:        # noqa: N801  marker, never a valid value
    pass


def _read(path: str) -> str:
    """ a regular file inside the pack, not a link; at most FILE_MAX bytes, UTF-8 """
    if os.path.islink(path):
        raise PackError('not a regular file')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))        # Security SOLL 3: no link race
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PackError('not a regular file')
        if st.st_size > FILE_MAX:
            raise PackError('file too big')
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, 'r', encoding='utf-8') as f:
        data = f.read(FILE_MAX + 1)
    if len(data) > FILE_MAX:
        raise PackError('file too big')
    return data


def read_info(folder: str) -> PackInfo:
    data = parse_data(_read(os.path.join(folder, INFO_FILE)), 'INFO')
    for field, kind in _INFO_FIELDS.items():
        if not isinstance(data.get(field), kind) or isinstance(data.get(field), bool):
            raise PackError(f'_info: {field} missing or of the wrong type')
    extra = set(data) - set(_INFO_FIELDS)
    if extra:
        raise PackError(f'_info: unknown field(s) {sorted(extra)}')
    code = data['code']
    if not _CODE.match(code) or code != os.path.basename(os.path.normpath(folder)):
        raise PackError('_info: code must be 2-3 lower case letters, the same as the folder name')
    name = data['name'].strip()
    if not name or len(name) > 40 or not name.isprintable() or _BAD_CHARS.search(name):
        raise PackError('_info: name must be 1-40 characters')
    if not _FLAG.match(data['flag']):
        raise PackError('_info: flag must be 2 capital letters (country code)')
    if not 0 <= data['index'] <= INDEX_MAX:
        raise PackError(f'_info: index must be 0-{INDEX_MAX}')
    return PackInfo(code, name, data['flag'], data['index'], folder)


def discover(root: str):
    """ ({index: PackInfo}, [(folder name, reason)]) of every folder under root with a valid _info.lang. Two packs
    with one index or one code: both refused (a stored language number must never change its meaning silently) """
    found, refused = {}, []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return {}, []
    if len(names) > PACKS_MAX:
        logger.warning(LOG_TAG + f'more than {PACKS_MAX} entries in the pack folder, the rest ignored')
        names = names[:PACKS_MAX]
    infos = []
    for name in names:
        folder = os.path.join(root, name)
        if os.path.islink(folder) or not os.path.isdir(folder):
            continue
        if not os.path.exists(os.path.join(folder, INFO_FILE)):
            continue
        try:
            infos.append(read_info(folder))
        except (PackError, OSError, UnicodeDecodeError) as ex:
            refused.append((name, str(ex)))
            logger.warning(LOG_TAG + f'pack {name!r} refused: {ex}')
    for info in infos:
        same = [i for i in infos if i.index == info.index or i.code == info.code]
        if len(same) > 1:
            refused.append((info.code, f'index {info.index} or code used twice'))
            logger.warning(LOG_TAG + f'pack {info.code!r} refused: index {info.index} or code used twice')
            continue
        found[info.index] = info
    return found, refused


def load_texts(info: PackInfo) -> dict:
    """ {key: text} of all area files; None values are left out (they fall back). A bad area file is skipped
    with one log line, the rest of the pack stays; a key in two areas: the first one (sorted) wins, logged """
    texts, seen = {}, {}
    try:
        names = sorted(os.listdir(info.path))
    except OSError as ex:
        logger.warning(LOG_TAG + f'pack {info.code!r} not readable: {type(ex).__name__}')
        return {}
    for fname in names:
        if not fname.endswith(EXT) or fname == INFO_FILE or not _AREA.match(fname[:-len(EXT)]):
            continue
        try:
            data = parse_data(_read(os.path.join(info.path, fname)), 'TEXTS')
        except (PackError, OSError, UnicodeDecodeError) as ex:
            logger.warning(LOG_TAG + f'pack {info.code!r}: {fname} skipped: {ex}')
            continue
        for key, value in data.items():
            if not isinstance(value, str):
                continue
            if key in seen:
                logger.warning(LOG_TAG + f'pack {info.code!r}: {key!r} in {seen[key]} and {fname}, first kept')
                continue
            seen[key] = fname
            texts[key] = value
    return texts


class LangStore:
    """ the packs of one folder; a language is loaded on first use. text() never raises """
    def __init__(self, root: str):
        self._root = root
        self._lock = threading.Lock()
        self._texts = {}
        self.packs, self.refused = discover(root)

    def languages(self) -> list:
        """ [(index, code, name, flag)] sorted by index, for the language choice """
        return [(i.index, i.code, i.name, i.flag) for _, i in sorted(self.packs.items())]

    def _get(self, index: int) -> dict:
        with self._lock:
            if index not in self._texts:
                info = self.packs.get(index)
                self._texts[index] = load_texts(info) if info else {}
            return self._texts[index]

    def text(self, key, index: int):
        """ the chosen language, then EN, then DE, then the key itself; empty texts count as missing """
        if not key:
            return key
        ref = None
        for idx in FALLBACK:
            ref = self._get(idx).get(key)
            if ref:
                break
        for idx in (index,) + FALLBACK:
            value = self._get(idx).get(key)
            if not value or not value.strip():
                continue
            if idx not in FALLBACK and ref is not None and signature(value) != signature(ref):
                continue        # Security MUSS 1: placeholders exactly as EN, else EN (fail-closed)
            return value
        return key

    def coverage(self, index: int, ref: int = EN) -> tuple:
        """ (translated, total): keys of ref that have a text in this language that differs from ref """
        base = self._get(ref)
        own = self._get(index)
        done = sum(1 for k, v in base.items() if (own.get(k) or '').strip() and own[k] != v)
        return done, len(base)
