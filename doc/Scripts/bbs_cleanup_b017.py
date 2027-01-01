#!/usr/bin/env python3
"""
B0.17 - one-time check of a PoPT BBS database (pms_in_msg) for damage caused by
the old receive parser.

Output is numbers only, no content (no calls, subjects, texts, BIDs).
Guide for sysops: doc/anleitungen/bbs_db_reparatur_b017.md.

Modes (user decision N22):
  (default)        dry run, read-only (mode=ro), counts of all categories
  --mode repair    (a) repair TEXT_IN_HEADER and FROM_BBS_EMPTY, mark F1_LOST
  --mode mark      (b) only mark F1_LOST
  F1_SUSPECT is never marked. Without --apply a mode only shows what it would change.
  --apply          really write. Only when the database is not in use (PoPT stopped): under one write
                   lock first a backup copy of popt_db (and -wal, -shm if there), then one transaction.
  Before anything: the schema (columns of pms_in_msg, pms_in_mark if there) and PRAGMA quick_check.

The mark goes into the table pms_in_mark (MSGID, BID, mark, ts), pms_in_msg keeps its
columns (sql_db/sql_str.py SQL_CREATE_PMS_IN_MARK_TAB; PoPT creates the same table at start).
SQLite only (popt_db). MySQL users: dry run only, the tool cannot open MySQL.

Usage (popt_db is in the data folder of PoPT):
    python3 -I bbs_cleanup_b017.py /path/to/popt_db                       # dry run
    python3 -I bbs_cleanup_b017.py /path/to/popt_db --mode repair         # what would change
    python3 -I bbs_cleanup_b017.py /path/to/popt_db --mode repair --apply # write (backup first)

Categories:
  F1_LOST        OpenBCM format (From:/To: directly below the R: lines). The old parser
                 dropped the first paragraph: the stored size is bigger than header and text
                 with CR line ends (+2 tolerance) and also than with CRLF line ends (the size
                 counts the line ends as sent, the box stores LF; R75: a correct CRLF mail is
                 no loss). Not recoverable, the mail can only be marked.
  F1_SUSPECT     same structure, but the loss cannot be measured (size missing or smaller
                 than the stored text, e.g. binary forward where size is not the text length)
  TEXT_IN_HEADER text sits in 'header': directly below the R: lines (FBB WP lines) or
                 as a block after a blank line without a head block: repairable (move into 'msg')
  FROM_BBS_EMPTY from_bbs empty, but the lowest R: line names the origin BBS: repairable
  BID_MISMATCH   stored BID differs from the $: BID of the R: lines (e.g. a PN stored
                 under the BID of a bulletin, B0.12): check by hand
  SUBJECT_NUMERIC subject is only digits/blanks (rest of an error output, e.g. ' 52')

Stdlib only, Python >= 3.8. Imports nothing from PoPT.
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import time

_STAMP = b'R:'
_HEAD = (b'from:', b'to:', b'to  :', b'from  :', b'x-', b'subject:', b'date:', b'message-id:', b'received:')
_RE_BID = re.compile(rb'\$:\s*(\S+)')
_RE_AT = re.compile(rb'@:?\s*([A-Za-z0-9]+)')
_RE_ADDR = re.compile(rb'@:?\s*([A-Za-z0-9][A-Za-z0-9.#_-]*)')

MARK_TEXT_INCOMPLETE = 'TEXT_INCOMPLETE'
# As SQL_CREATE_PMS_IN_MARK_TAB (sql_db/sql_str.py) - checked by tests/test_bbs_cleanup_b017.py
MARK_TABLE_DDL = """CREATE TABLE IF NOT EXISTS pms_in_mark (
    `MSGID` int NOT NULL,
    `BID` varchar(20) NULL,
    `mark` varchar(30) NOT NULL,
    `ts` varchar(30) NOT NULL,
    PRIMARY KEY (MSGID, mark)
);"""
SQL_TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
DB_SIDE_FILES = ('', '-wal', '-shm')
MSG_COLS = ('MSGID', 'typ', 'header', 'msg', 'size', 'from_bbs', 'BID', 'subject')
MARK_COLS = ('MSGID', 'BID', 'mark', 'ts')
LOSS_TOLERANCE = 2          # bytes beyond the 2 line-end bytes between header and text (correct rows: exactly 2)


class SchemaError(RuntimeError):
    """ not a PoPT BBS database of a known form: nothing is read further, nothing written """


def _b(val) -> bytes:
    if val is None:
        return b''
    if isinstance(val, bytes):
        return val
    return str(val).encode('latin-1', 'replace')


def _eol(data: bytes) -> bytes:
    for eol in (b'\r\n', b'\n\r', b'\r', b'\n'):
        if eol in data:
            return eol
    return b'\r'


def _is_head(line: bytes) -> bool:
    low = line.lower()
    if low.startswith(b'x-'):
        colon = low.find(b':')
        return 0 < colon < 40 and b' ' not in low[:colon]
    return any(low.startswith(h) for h in _HEAD)


def classify(header, msg, size, from_bbs, bid, subject) -> list:
    """ Returns the list of categories for one row (pure, testable). """
    cats = []
    h = _b(header)
    m = _b(msg)
    eol = _eol(h + m)
    lines = h.split(eol)
    # header = title, R: lines, maybe head block; blocks separated by an empty line
    blocks = h.split(eol + eol)
    first = blocks[0].split(eol)
    stamps = [ln for ln in first[1:] if ln.startswith(_STAMP)]
    after_stamps = [ln for ln in first[1:] if ln and not ln.startswith(_STAMP)]
    obcm_format = bool(stamps) and bool(after_stamps) and _is_head(after_stamps[0])

    if obcm_format:
        try:
            diff = int(size) - len(h) - len(m)
        except (TypeError, ValueError):
            diff = None
        # with CRLF on the air every stored line end was one byte more (h and m are stored with LF or CR)
        crlf = None if diff is None else diff - (h + m).count(eol[-1:]) - 2
        if diff is not None and diff > 2 + LOSS_TOLERANCE and not -LOSS_TOLERANCE <= crlf <= LOSS_TOLERANCE:
            cats.append('F1_LOST')
        elif diff is None or diff < 0:
            cats.append('F1_SUSPECT')

    if stamps and after_stamps and not obcm_format:
        # text (e.g. FBB WP lines 'On yymmdd ...') directly below the R: lines
        cats.append('TEXT_IN_HEADER')
    elif len(blocks) > 1 and not obcm_format:
        second = [ln for ln in blocks[1].split(eol) if ln]
        if second and not _is_head(second[0]):
            cats.append('TEXT_IN_HEADER')

    all_stamps = [ln for ln in lines if ln.startswith(_STAMP)]
    if all_stamps and not str(from_bbs or '').strip():
        if _RE_AT.search(all_stamps[-1]):
            cats.append('FROM_BBS_EMPTY')

    stamp_bids = set()
    for ln in all_stamps:
        found = _RE_BID.search(ln)
        if found:
            stamp_bids.add(found.group(1).decode('latin-1').strip().upper())
    if stamp_bids and str(bid or '').strip().upper() not in stamp_bids:
        cats.append('BID_MISMATCH')

    if subject is not None and str(subject).strip() and re.fullmatch(r'[\d\s]+', str(subject)):
        cats.append('SUBJECT_NUMERIC')
    return cats


def repair_text_in_header(header, msg):
    """ Moves text that sits in 'header' to the front of 'msg'. Only line ends may differ,
    no other byte is lost or added (checked). None if nothing to do. """
    h = _b(header)
    m = _b(msg)
    eol = _eol(h + m)
    blocks = h.split(eol + eol)
    first = blocks[0].split(eol)
    cut = None
    for i, ln in enumerate(first[1:], start=1):
        if ln and not ln.startswith(_STAMP):
            cut = i
            break
    stamps = [ln for ln in first[1:] if ln.startswith(_STAMP)]
    if cut is not None and stamps and not _is_head(first[cut]):
        new_h = eol.join(first[:cut])
        moved = eol.join(first[cut:])
        if len(blocks) > 1:
            moved += eol + eol + (eol + eol).join(blocks[1:])
    elif len(blocks) > 1 and cut is None:
        second = [ln for ln in blocks[1].split(eol) if ln]
        if not second or _is_head(second[0]):
            return None
        new_h = blocks[0]
        moved = (eol + eol).join(blocks[1:])
    else:
        return None
    new_m = moved + (eol + eol + m if m else b'')
    # nothing may get lost or added except line ends
    if (new_h + new_m).replace(eol, b'') != (h + m).replace(eol, b''):
        return None
    return new_h, new_m


def repair_from_bbs(header):
    """ Origin BBS address from the lowest R: line ('@:ADDR' or 'nnn@ADDR'), upper case. """
    h = _b(header)
    stamps = [ln for ln in h.split(_eol(h)) if ln.startswith(_STAMP)]
    if not stamps:
        return ''
    found = _RE_ADDR.search(stamps[-1])
    if not found:
        return ''
    return found.group(1).decode('latin-1').strip('.').upper()


_COLS = ', '.join(MSG_COLS)


def _plan(row, mode, marked=frozenset()):
    msgid, typ, header, msg, size, from_bbs, bid, subject = row
    cats = classify(header, msg, size, from_bbs, bid, subject)
    todo = {}
    if mode in ('repair', 'mark') and 'F1_LOST' in cats and msgid not in marked:
        todo['mark'] = True
    if mode == 'repair':
        if 'TEXT_IN_HEADER' in cats:
            rep = repair_text_in_header(header, msg)
            if rep:
                todo['text'] = rep
        if 'FROM_BBS_EMPTY' in cats:
            addr = repair_from_bbs(header)
            if addr:
                todo['from_bbs'] = addr
    return cats, todo


def _count(res, key, typ):
    ent = res.setdefault(key, {'total': 0, 'by_typ': {}})
    ent['total'] += 1
    ent['by_typ'][typ] = ent['by_typ'].get(typ, 0) + 1


def _uri(db_path: str, mode: str) -> str:
    """ a file URI that keeps '?', '#' and '%' of a path as they are """
    from urllib.parse import quote
    return 'file:' + quote(os.path.abspath(db_path)) + '?mode=' + mode


def _columns(con, table: str) -> set:
    return {row[1] for row in con.execute(f"PRAGMA table_info({table})")}


def check_db(con):
    """ R75: the columns the tool reads and writes, and an intact file - else SchemaError, nothing done """
    missing = [c for c in MSG_COLS if c not in _columns(con, 'pms_in_msg')]
    if missing:
        raise SchemaError('not a PoPT BBS database (pms_in_msg without ' + ', '.join(missing) + ')')
    mark = _columns(con, 'pms_in_mark')
    if mark and any(c not in mark for c in MARK_COLS):
        raise SchemaError('pms_in_mark has an unknown form')
    found = con.execute('PRAGMA quick_check').fetchone()
    if not found or str(found[0]).lower() != 'ok':
        raise SchemaError('the database file is damaged (PRAGMA quick_check) - restore a backup first')


def _marked(con) -> frozenset:
    """ R75: MSGIDs already marked by an earlier run - a second dry run shows nothing to change """
    if not _columns(con, 'pms_in_mark'):
        return frozenset()
    return frozenset(r[0] for r in con.execute("SELECT MSGID FROM pms_in_mark WHERE mark = ?",
                                               (MARK_TEXT_INCOMPLETE,)))


def scan(db_path: str, mode='') -> dict:
    con = sqlite3.connect(_uri(db_path, 'ro'), uri=True)
    try:
        check_db(con)
        res = {'rows': 0, 'by_typ': {}, 'categories': {}, 'changes': {}}
        marked = _marked(con)
        for row in con.execute(f"SELECT {_COLS} FROM pms_in_msg"):
            res['rows'] += 1
            typ = str(row[1] or '?')
            res['by_typ'][typ] = res['by_typ'].get(typ, 0) + 1
            cats, todo = _plan(row, mode, marked)
            for cat in cats:
                _count(res['categories'], cat, typ)
            for key in todo:
                _count(res['changes'], key, typ)
        return res
    finally:
        con.close()


def backup(db_path: str, target_dir=''):
    """ Copies popt_db, -wal and -shm. Returns the directory. Raises on any error. """
    if not target_dir:
        target_dir = os.path.join(os.path.dirname(os.path.abspath(db_path)),
                                  'b017_backup_' + time.strftime('%Y%m%d-%H%M%S'))
    os.makedirs(target_dir, exist_ok=False)
    for side in DB_SIDE_FILES:
        src = db_path + side
        if os.path.exists(src):
            dst = os.path.join(target_dir, os.path.basename(src))
            shutil.copy2(src, dst)
            if os.path.getsize(dst) != os.path.getsize(src):
                raise OSError('backup size mismatch: ' + os.path.basename(src))
    return target_dir


def apply(db_path: str, mode: str, backup_dir='') -> dict:
    """ Writes the changes of the mode in one transaction. R75: the backup is made under the same write lock,
        so no other program writes between the copy and the change. """
    con = sqlite3.connect(_uri(db_path, 'rw'), uri=True, timeout=2, isolation_level=None)
    try:
        check_db(con)
        busy = con.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
        if busy and busy[0]:
            raise RuntimeError('database is in use (PoPT running?) - stop PoPT and try again')
        ts = time.strftime(SQL_TIME_FORMAT, time.gmtime())
        con.execute('BEGIN IMMEDIATE')
        try:
            res = {'backup': backup(db_path, backup_dir), 'written': {}}
            con.execute(MARK_TABLE_DDL)
            rows = con.execute(f"SELECT {_COLS} FROM pms_in_msg").fetchall()
            for row in rows:
                msgid, typ, bid = row[0], str(row[1] or '?'), row[6]
                _cats, todo = _plan(row, mode)
                if todo.get('mark'):
                    cur = con.execute("INSERT OR IGNORE INTO pms_in_mark (MSGID, BID, mark, ts) VALUES (?, ?, ?, ?)",
                                      (msgid, bid, MARK_TEXT_INCOMPLETE, ts))
                    if cur.rowcount:
                        _count(res['written'], 'mark', typ)
                if 'text' in todo:
                    new_h, new_m = todo['text']
                    con.execute("UPDATE pms_in_msg SET header = ?, msg = ? WHERE MSGID = ?",
                                (sqlite3.Binary(new_h), sqlite3.Binary(new_m), msgid))
                    _count(res['written'], 'text', typ)
                if 'from_bbs' in todo:
                    con.execute("UPDATE pms_in_msg SET from_bbs = ? WHERE MSGID = ? "
                                "AND (from_bbs IS NULL OR from_bbs = '')", (todo['from_bbs'], msgid))
                    _count(res['written'], 'from_bbs', typ)
            con.execute('COMMIT')
        except BaseException:
            con.execute('ROLLBACK')
            raise
        return res
    finally:
        con.close()


def _line(name, ent):
    ent = ent or {'total': 0, 'by_typ': {}}
    detail = '  '.join(f'{k}={v}' for k, v in sorted(ent['by_typ'].items()))
    return f'{name:16} {ent["total"]:6}  {detail}'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='B0.17: numbers only. Dry run by default.')
    ap.add_argument('db', help='path to popt_db')
    ap.add_argument('--mode', choices=('repair', 'mark'), default='',
                    help='repair = (a) repair + mark F1_LOST, mark = (b) only mark F1_LOST')
    ap.add_argument('--apply', action='store_true', help='really write (backup first, PoPT must be stopped)')
    ap.add_argument('--backup-dir', default='', help='backup directory (default: next to popt_db)')
    ap.add_argument('--json', action='store_true', help='output as JSON')
    args = ap.parse_args(argv)
    if args.apply and not args.mode:
        print('--apply needs --mode repair or --mode mark', file=sys.stderr)
        return 2
    if not os.path.isfile(args.db):
        print('database file not found', file=sys.stderr)
        return 2
    try:
        res = scan(args.db, args.mode)
        if args.apply:
            res['apply'] = apply(args.db, args.mode, args.backup_dir)
    except (sqlite3.Error, OSError, RuntimeError) as ex:
        print(f'Error, nothing written: {ex}', file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, indent=1, sort_keys=True))
        return 0
    print('B0.17 ' + ('APPLY' if args.apply else 'dry run') + (f' (mode {args.mode})' if args.mode else '')
          + ' - numbers only')
    print(f"pms_in_msg rows: {res['rows']}  " + '  '.join(f'{k}={v}' for k, v in sorted(res['by_typ'].items())))
    print('Found:')
    for cat in ('F1_LOST', 'F1_SUSPECT', 'TEXT_IN_HEADER', 'FROM_BBS_EMPTY', 'BID_MISMATCH', 'SUBJECT_NUMERIC'):
        print('  ' + _line(cat, res['categories'].get(cat)))
    if args.mode:
        print('Would change:' if not args.apply else 'Planned:')
        for key in ('mark', 'text', 'from_bbs'):
            print('  ' + _line(key, res['changes'].get(key)))
    if args.apply:
        print('Written:')
        for key in ('mark', 'text', 'from_bbs'):
            print('  ' + _line(key, res['apply']['written'].get(key)))
        print('Backup: ' + res['apply']['backup'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
