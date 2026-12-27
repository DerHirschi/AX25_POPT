"""
R72 PRIO 110 (DEV-FileTransfer; sketch berichte/SKIZZE_PRIO110_PACSAT_CLI.md, SECURITY>FILETRANSFER-24,
KOORDINATION>FILETRANSFER-64): files that users put into the PACSAT broadcast (FS PACSAT).

- the book data/ft_pacsat/out_owner.json: who put which file of the out folder in ({name: {call, time, size,
  from}}) and the puts per base call and day (kept DAYS_KEEP days). A file without an entry is the sysop's.
  An entry whose file is gone drops out when the book is written next.
- limits (ft_cfg): pb_tx_user_max_kb per file (and pb_tx_max_size_kb), pb_tx_user_per_day per base call (withdrawing
  gives nothing back), pb_tx_user_max_files (at most pb_tx_max_files - 1) / pb_tx_user_total_kb for all user files of the out folder together.
- a broken book is fail closed (KANN 4): nobody puts anything in until the sysop repairs or deletes it; one
  WARNING; it is never reset to 0 here.
- the name on the air (PFH, directory) is cleaned first (SOLL 2): printable ASCII only, no / \\ or control
  characters, NAME_MAX at most, replaced rather than refused.
- every put and withdraw: one audit line (safe_text) and the notice 'pacsat_user' (put only).

Bytes only: the CLI opens the listed file (ShareOpener) and hands the data in; no path is taken here.

    put(call, name, data, cfg, origin)  -> (True, stored name) / (False, reason)
    withdraw(call, name, sysop=False)   -> (True, '') / (False, reason)
    files_of(call)                      -> [{name, size, time}] own entries whose file is there
    owner_of(name)                      -> base call or ''
    owners()                            -> {name: call} ({} when the book is broken)
    forget(name)                        -> the sysop removed the file: drop its entry
"""
import json
import os
import threading
import time
import unicodedata

from cfg.logger_config import logger

BOOK = 'out_owner.json'
ENTRIES_MAX = 256           # names in the book (only user files; the limits keep it far below)
CALLS_MAX = 512             # calls counted per day
DAYS_KEEP = 2               # day counters kept (today and yesterday)
NAME_MAX = 64               # characters of a cleaned name (the PFH user name may be longer; the list stays short)
DETAIL_NAME_MAX = 64        # characters of the name in the notice detail
FROM_MAX = 80
_lock = threading.Lock()


class BookBroken(Exception):
    """ the book cannot be read: no put until the sysop repairs it (fail closed) """


def _root(root):
    if root is None:
        from ax25.ax25_ft.pacsat.pb_tx import ROOT
        return ROOT
    return root


def _path(root) -> str:
    return os.path.join(_root(root), BOOK)


def _day(now: float) -> str:
    return time.strftime('%Y-%m-%d', time.localtime(now))


def clean_name(name: str) -> str:
    """ SOLL 2: the name everybody receives - printable ASCII without / \\ and control characters (others become
        '_', letters with accents their base letter), no leading dot, at most NAME_MAX (the extension kept) """
    text = unicodedata.normalize('NFKD', str(name or ''))
    out = []
    for char in text:
        if unicodedata.combining(char):
            continue
        out.append(char if 32 < ord(char) < 127 and char not in '/\\' else '_')
    clean = ''.join(out).strip('._ ') or 'file'
    if len(clean) > NAME_MAX:
        stem, ext = os.path.splitext(clean)
        ext = ext[:12]
        clean = stem[:NAME_MAX - len(ext)] + ext
    return clean


def _load(root) -> dict:
    """ the book; {} parts when missing; BookBroken when it cannot be read (logged once per call site) """
    path = _path(root)
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return {'files': {}, 'days': {}}
    except (OSError, ValueError) as ex:
        raise BookBroken(type(ex).__name__) from None
    if not isinstance(raw, dict) or not isinstance(raw.get('files', {}), dict) \
            or not isinstance(raw.get('days', {}), dict):
        raise BookBroken('shape')
    files = {}
    for name, ent in raw.get('files', {}).items():
        if not isinstance(name, str) or not isinstance(ent, dict) or not isinstance(ent.get('call'), str):
            raise BookBroken('entry')
        files[name] = ent
    days = {}
    for day, counts in raw.get('days', {}).items():
        if not isinstance(counts, dict) or not all(isinstance(v, int) and not isinstance(v, bool)
                                                   for v in counts.values()):
            raise BookBroken('day')
        days[str(day)] = counts
    return {'files': files, 'days': days}


def _save(book: dict, root, now: float):
    folder = _root(root)
    os.makedirs(folder, exist_ok=True)
    keep = sorted(book['days'])[-DAYS_KEEP:]
    book['days'] = {d: dict(list(book['days'][d].items())[-CALLS_MAX:]) for d in keep if d >= _day(now - 86400 * DAYS_KEEP)}
    if len(book['files']) > ENTRIES_MAX:
        book['files'] = dict(sorted(book['files'].items(), key=lambda kv: kv[1].get('time', 0))[-ENTRIES_MAX:])
    tmp = _path(root) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(book, fh, ensure_ascii=True, indent=0, sort_keys=True)
    os.replace(tmp, _path(root))


def _present(book: dict, root) -> dict:
    """ the entries whose file is still a regular file of the out folder """
    from ax25.ax25_ft.pacsat import pb_tx
    names = {f['name']: f for f in pb_tx.out_files(_root(root), limit=1000)}
    return {n: e for n, e in book['files'].items() if n in names}


def _warn_broken(ex):
    logger.warning(f"PACSAT user: the book {BOOK} cannot be read ({ex}) - FS PACSAT refused until the sysop "
                   f"repairs or deletes it")


def owners(root: str = None) -> dict:
    """ {name: base call} of the user files that are still there with the size of the entry ({} when the book is
        broken: the list then shows no owner). A file the sysop put in later under the same name is his: the size
        differs, or forget() dropped the entry when it was removed """
    from ax25.ax25_ft.pacsat import pb_tx
    try:
        book = _load(root)
    except BookBroken:
        return {}
    sizes = {f['name']: f['size'] for f in pb_tx.out_files(_root(root), limit=1000)}
    return {n: str(e.get('call', '')) for n, e in book['files'].items() if sizes.get(n) == e.get('size')}


def forget(name: str, root: str = None):
    """ the sysop removed `name` from the out folder (pacsat.out_remove): its entry goes too """
    with _lock:
        try:
            book = _load(root)
        except BookBroken:
            return
        if book['files'].pop(name, None) is not None:
            try:
                _save(book, root, time.time())
            except OSError as ex:
                logger.warning(f"PACSAT user: book not written after a remove ({type(ex).__name__})")


def owner_of(name: str, root: str = None) -> str:
    return owners(root).get(name, '')


def files_of(call: str, root: str = None) -> list:
    """ [{name, size, time}] of the own entries whose file is in the out folder """
    try:
        with _lock:
            book = _load(root)
    except BookBroken:
        return []
    return [dict(name=n, size=int(e.get('size', 0)), time=float(e.get('time', 0)))
            for n, e in sorted(_present(book, root).items()) if e.get('call') == call]


def put(call: str, name: str, data: bytes, cfg: dict, origin: str = '', root: str = None, now: float = None):
    """ call: the proven base call (never an input). (True, stored name) or (False, reason text for the CLI) """
    from ax25.ax25_ft.pacsat import pb_tx
    from cfg.log_helpers import safe_text
    now = time.time() if now is None else now
    size = len(data)
    max_bytes = min(int(cfg.get('pb_tx_user_max_kb', 256)), int(cfg.get('pb_tx_max_size_kb', 2048))) * 1024
    if not size:
        return False, 'File is empty'
    if size > max_bytes:
        return False, f"File too large (limit {max_bytes // 1024} KB)"
    with _lock:
        try:
            book = _load(root)
        except BookBroken as ex:
            _warn_broken(ex)
            return False, 'PACSAT list not readable, ask the sysop'
        today = book['days'].setdefault(_day(now), {})
        if today.get(call, 0) >= int(cfg.get('pb_tx_user_per_day', 3)):
            return False, 'Limit per day reached, try again tomorrow'
        present = _present(book, root)
        if len(present) >= min(int(cfg.get('pb_tx_user_max_files', 4)), int(cfg.get('pb_tx_max_files', 16)) - 1):
            return False, 'Too many broadcasts of users, try again later'
        if sum(int(e.get('size', 0)) for e in present.values()) + size > int(cfg.get('pb_tx_user_total_kb', 1024)) * 1024:
            return False, 'Broadcast space of users full, try again later'
        try:
            stored = pb_tx.out_add_data(clean_name(name), data, max_bytes, _root(root))
        except (ValueError, OSError) as ex:
            logger.warning(f"PACSAT user: {call} put refused: {ex}")
            return False, 'File cannot be stored'
        present[stored] = dict(call=call, time=now, size=size, **{'from': safe_text(origin)[:FROM_MAX]})
        book['files'] = present
        today[call] = today.get(call, 0) + 1
        try:
            _save(book, root, now)
        except OSError as ex:
            pb_tx.out_remove(stored, _root(root))      # no file on the air without its owner in the book
            logger.warning(f"PACSAT user: book not written ({type(ex).__name__}), {stored!r} taken back")
            return False, 'File cannot be stored'
    logger.info(f"PACSAT: {call} put {safe_text(stored)!r} ({size} bytes) from {safe_text(origin)}")
    audit('pacsat_put', call, name=safe_text(stored)[:DETAIL_NAME_MAX], size=size,
          origin=safe_text(origin)[:FROM_MAX])
    _notify(call, stored)
    return True, stored


def withdraw(call: str, name: str, sysop: bool = False, root: str = None, now: float = None):
    """ the own entry `name` (sysop: any user entry) off the out folder and the book """
    from ax25.ax25_ft.pacsat import pb_tx
    from cfg.log_helpers import safe_text
    now = time.time() if now is None else now
    with _lock:
        try:
            book = _load(root)
        except BookBroken as ex:
            _warn_broken(ex)
            return False, 'PACSAT list not readable, ask the sysop'
        present = _present(book, root)
        ent = present.get(name)
        if ent is None or (not sysop and ent.get('call') != call):
            return False, 'No such broadcast'
        if not pb_tx.out_remove(name, _root(root)):
            return False, 'No such broadcast'
        del present[name]
        book['files'] = present
        try:
            _save(book, root, now)
        except OSError as ex:
            logger.warning(f"PACSAT user: book not written after the withdraw ({type(ex).__name__})")
    logger.info(f"PACSAT: {call} withdrew {safe_text(name)!r} of {ent.get('call')}")
    audit('pacsat_withdraw', call, name=safe_text(name)[:DETAIL_NAME_MAX], by=call, owner=str(ent.get('call') or ''),
          sysop=bool(sysop))
    return True, ''


def audit(action: str, call: str, **detail):
    """ one line in the security audit (SECURITY>FILETRANSFER-26 SOLL 1): who put what on the air, who took a
        broadcast off; names only, never the content; never raises """
    try:
        from core.security import get_security
        get_security().audit('ft', action, call=str(call or ''), **detail)
    except Exception as ex:     # noqa: BLE001 - the audit must not break the put or the withdraw
        logger.warning(f"PACSAT user: audit not written ({type(ex).__name__})")


def _notify(call: str, name: str):
    """ notice 'pacsat_user' to the sysop: text without foreign data, call and name only in detail; never raises """
    try:
        from cfg.log_helpers import safe_text
        from core import notify
        notify.publish('pacsat_user', notify.message('pacsat_user'),
                       detail=f"{call}: {safe_text(name)[:DETAIL_NAME_MAX]}", key='pacsat_user')
    except Exception as ex:
        logger.debug(f"PACSAT user: notice failed: {ex!r}")
