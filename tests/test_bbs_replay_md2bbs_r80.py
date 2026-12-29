"""
PRIO 177 (KOORDINATION>BBS-225, R80): replay of the anonymised data of a real box, old (before the switch of
23.12.) and new (29.12.). The data never go into the repository: POPT_FUNK_MD2BBS_REF names the folder with
md2bbs_alt.json / md2bbs_neu.json ({table: {cols, rows}}, blobs as {"b64": ...}); without it every test is
skipped. suite.sh passes only plain names to the test hosts: a folder in the root of the test copy
(POPT_FUNK_MD2BBS_REF=_md2bbs_ref), deleted with the copy. Calls in the data are pseudonyms MD<n>xxx, addresses 10.0.x.y; nothing of the data is printed but
counts and the first few calls of a mismatch.

Checked with today's code, each block well under 5 min:
  heads     every stored mail goes through the receive parser (parse_rx_mail): no exception, no ERROR line;
            the R: way read today is the stored one, a title extra line before the R: lines too (F1);
            the sender's box (WP: what the user DB learns) is the stored one wherever one was stored
  ways      the way table learnt from all R: lines (with the own box filter of the forward session) is the
            table the box has, but for the double stamps older versions counted twice (fixed in R79, R7)
  subjects  reply_subject on every subject of in, out and the forward queue: no exception, one prefix, the count
            one up, never longer than SUBJECT_MAX
  bids      every BID of the box is known after a DB load and its backfill: offered again it is refused
  switch    the old DB loaded, the new rows on top: no stored row is changed or lost
"""
import ast
import base64
import json
import logging
import os
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order)
from bbs.bbs_fnc import parse_forward_header, parse_fwd_paths, r_hops
from bbs.bbs_fwd_connection import BBSConnection, parse_rx_mail
from bbs.bbs_subject import SUBJECT_MAX, reply_subject, split_reply
from db_fixtures import make_memory_db

ENV = 'POPT_FUNK_MD2BBS_REF'
FILES = ('md2bbs_alt.json', 'md2bbs_neu.json')
OWN_CALL = 'MD0AAA'             # the box itself: its pms_cfg 'user' (no way to it in its own table)
TABLES = ('pms_in_msg', 'pms_out_msg', 'pms_fwd_q', 'fwdPaths', 'fwdNodes')
KEYS = {'pms_in_msg': 'MSGID', 'pms_out_msg': 'MID', 'pms_fwd_q': 'FWDID'}
# ways the box did not learn although its mails hold them (KOORDINATION>BBS-231 F2): two mails of 28.12.
# 00:15 / 00:16 came over the passive forward (heard, not received) - passive mails create no routes (3.6)
KNOWN_NOT_LEARNT = {('MD6AAF', 'MD6AAF', 1)}
_CACHE = {}


def folder() -> str:
    path = os.environ.get(ENV, '')
    return path if path and all(os.path.isfile(os.path.join(path, f)) for f in FILES) else ''


def load(name: str) -> dict:
    if name not in _CACHE:
        with open(os.path.join(folder(), name), encoding='utf-8') as fh:
            _CACHE[name] = json.load(fh)
    return _CACHE[name]


def rows(data: dict, table: str) -> list:
    cols = data[table]['cols']
    return [dict(zip(cols, r)) for r in data[table]['rows']]


def blob(value) -> bytes:
    if isinstance(value, dict) and 'b64' in value:
        return base64.b64decode(value['b64'])
    return (value or '').encode('latin-1') if isinstance(value, str) else bytes(value or b'')


def db_value(value):
    return blob(value) if isinstance(value, dict) else value


def stored_path(row) -> list:
    try:
        path = ast.literal_eval(row['path']) if row['path'] else []
    except (ValueError, SyntaxError):
        return []
    return [line for line in path if line]          # older versions stored a trailing ''


def wire_text(row) -> bytes:
    """ the mail as it came over the air: title, R: lines, head, text - one CR as line end (the DB keeps the
        head with LF and the text as it came) """
    head, body = blob(row['header']), blob(row['msg'])
    if not body.startswith((b'\n', b'\r')):
        head += b'\n'
    return (head + body).replace(b'\r\n', b'\r').replace(b'\n', b'\r')


def receive(row) -> dict:
    to_bbs = str(row['to_bbs'] or '').split('.')[0] or 'EU'
    hdr = parse_forward_header(f"FB {row['typ']} {row['from_call']} {to_bbs} {row['to_call']} {row['BID']} "
                               f"{max(1, int(row['size'] or 1))}")
    if hdr is None:
        return {}
    hdr.update(hold=False, bin_mode=False)
    headers = {hdr['bid_mid']: hdr}
    parse_rx_mail(headers, wire_text(row), 'R177 ')
    return headers[hdr['bid_mid']]


def calls(path) -> list:
    return [call for call, _addr, _ts in r_hops(path)]


class Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage()[:120])


def quiet(test):
    """ the receive parser logs every mail at DEBUG/INFO; only ERROR lines are kept and counted """
    handler = Errors()
    for name in ('PoPT', 'BBS'):
        log = logging.getLogger(name)
        log.addHandler(handler)
        old = log.level
        log.setLevel(logging.ERROR)
        test.addCleanup(log.setLevel, old)
        test.addCleanup(log.removeHandler, handler)
    return handler


@unittest.skipUnless(folder(), f'{ENV} names no folder with {" / ".join(FILES)}')
class Heads(unittest.TestCase):
    def test_every_head_parses_and_keeps_its_way(self):
        for name in FILES:
            with self.subTest(file=name):
                errors = quiet(self)
                count, older, own, other = 0, 0, 0, []
                for row in rows(load(name), 'pms_in_msg'):
                    got = receive(row)
                    self.assertTrue(got, f'FB line of {row["BID"]} refused')
                    count += 1
                    want = calls(stored_path(row))
                    have = calls(got.get('path') or [])
                    lines = blob(row['header']).split(b'\n')
                    second = len(lines) > 2 and not lines[1].startswith(b'R:') and lines[2].startswith(b'R:')
                    if row['from_bbs'] and got.get('sender_bbs') != row['from_bbs']:
                        other.append((row['BID'], 'sender_bbs (WP)', bool(got.get('sender_bbs'))))
                    if have == want:
                        continue
                    if want == [OWN_CALL] and have[:1] == [OWN_CALL]:
                        own += 1        # a copy / forward the box made itself: its stamp on top, the old R: lines
                        continue        # stay in the head, the stored way is the new mail's (KOORDINATION, R80)
                    if second:
                        older += 1      # PRIO 177 F1: a title extra line before the R: lines lost the way
                        continue
                    other.append((row['BID'], want[:3], have[:3]))
                self.assertEqual(errors.lines, [], f'{name}: ERROR lines while parsing')
                self.assertEqual(other, [], f'{name}: {len(other)} of {count} ways differ')
                self.assertEqual(older, 0, f'{name}: heads with a title extra line lost their way (F1)')


@unittest.skipUnless(folder(), f'{ENV} names no folder with {" / ".join(FILES)}')
class Ways(unittest.TestCase):
    @staticmethod
    def learn(db, row):
        path = parse_fwd_paths(stored_path(row))
        bid = row['BID']
        fake = SimpleNamespace(_rx_msg_header={bid: {'fwd_path': path}},
                               _bbs=SimpleNamespace(get_pms_cfg=lambda: {'user': OWN_CALL}))
        BBSConnection._own_box_learns_nothing(fake, bid, '')
        path = fake._rx_msg_header[bid]['fwd_path']
        if path:
            db._fwd_paths_insert(path)
            db._fwd_path_node_insert(path)

    @staticmethod
    def table(found) -> set:
        return {(str(r['destBBS']).upper(), str(r['path']).upper().replace('>', ' '), int(r['hops'])) for r in found}

    def test_the_way_table_of_the_box(self):
        for name in FILES:
            with self.subTest(file=name):
                quiet(self)
                data = load(name)
                db = make_memory_db(with_data=False)
                for row in sorted(rows(data, 'pms_in_msg'), key=lambda r: str(r['rx_time'] or '')):
                    self.learn(db, row)
                cols = [c[0] for c in db._send_query("SELECT name FROM pragma_table_info('fwdPaths');")]
                learnt = self.table(dict(zip(cols, r)) for r in db._send_query('SELECT * FROM fwdPaths;') or [])
                box = self.table(rows(data, 'fwdPaths'))
                box = {w for w in box if OWN_CALL not in w[1].split()}     # loops learnt before BBS-202 (R79)
                double = {w for w in box if any(x == y for x, y in zip(w[1].split(), w[1].split()[1:]))}
                fixed = {(d, ' '.join(c for i, c in enumerate(p.split()) if i == 0 or c != p.split()[i - 1]), 0)
                         for d, p, _h in double}
                fixed = {(d, p, len(p.split())) for d, p, _h in fixed}       # R7: a double stamp counts once
                want = (box - double) | fixed
                self.assertEqual(sorted(want - learnt)[:3], [], f'{name}: {len(want - learnt)} ways not learnt')
                extra = learnt - want - KNOWN_NOT_LEARNT
                self.assertEqual(sorted(extra)[:3], [], f'{name}: {len(extra)} ways too many')


@unittest.skipUnless(folder(), f'{ENV} names no folder with {" / ".join(FILES)}')
class Subjects(unittest.TestCase):
    def test_reply_subject_on_every_subject(self):
        for name in FILES:
            data = load(name)
            for table in ('pms_in_msg', 'pms_out_msg', 'pms_fwd_q'):
                with self.subTest(file=name, table=table):
                    bad = []
                    for row in rows(data, table):
                        subject = row['subject'] or ''
                        cp, count, _rest = split_reply(subject)
                        answer = reply_subject(subject)
                        cp2, count2, _rest2 = split_reply(answer)
                        if len(answer) > SUBJECT_MAX or (cp2, count2) != (cp, min(count + 1, 9999)) \
                                or split_reply(reply_subject(answer))[1] != min(count + 2, 9999):
                            bad.append(row.get('BID'))
                    self.assertEqual(bad[:5], [], f'{len(bad)} subjects')


@unittest.skipUnless(folder(), f'{ENV} names no folder with {" / ".join(FILES)}')
class Bids(unittest.TestCase):
    def test_every_bid_known_after_load_and_backfill(self):
        for name in FILES:
            with self.subTest(file=name):
                quiet(self)
                data = load(name)
                db = make_memory_db(with_data=False)
                for table in ('pms_in_msg', 'pms_out_msg'):
                    insert(db, table, rows(data, table))
                db.bbs_bid_backfill()
                missing = [r['BID'] for t in ('pms_in_msg', 'pms_out_msg') for r in rows(data, t)
                           if r['BID'] and not db.bbs_bid_exists(str(r['BID']).upper())]
                self.assertEqual(missing[:5], [], f'{name}: {len(missing)} BIDs unknown after the backfill')
                again = [r['BID'] for r in rows(data, 'pms_in_msg') if not db.bbs_check_mid_exists(r['BID'])]
                self.assertEqual(again[:5], [], f'{name}: a stored BID offered again is not refused')


def insert(db, table: str, found: list):
    if not found:
        return
    cols = list(found[0])
    query = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))});"
    for row in found:
        db._commit_query_bin(query, tuple(db_value(row[c]) for c in cols))


def unique(found: list, key: str) -> tuple:
    """ the rows with a key seen once; the anonymisation gave some different BIDs one pseudonym (a FWDID is a
        PRIMARY KEY in the box), those rows are left out and counted """
    seen, out, dup = set(), [], 0
    for row in found:
        if row[key] in seen:
            dup += 1
            continue
        seen.add(row[key])
        out.append(row)
    return out, dup


def keyed(db, table: str) -> dict:
    cols = [c[0] for c in db._send_query(f"SELECT name FROM pragma_table_info('{table}');")]
    key = KEYS[table]
    return {r[cols.index(key)]: r for r in db._send_query(f'SELECT * FROM {table};') or []}


@unittest.skipUnless(folder(), f'{ENV} names no folder with {" / ".join(FILES)}')
class Switch(unittest.TestCase):
    def test_old_db_loaded_new_rows_on_top_nothing_lost(self):
        quiet(self)
        old, new = load(FILES[0]), load(FILES[1])
        db = make_memory_db(with_data=False)
        for table in TABLES:
            schema = {c[0] for c in db._send_query(f"SELECT name FROM pragma_table_info('{table}');")}
            with self.subTest(table=table):
                self.assertLessEqual(set(old[table]['cols']), schema, 'an old column the new schema lacks')
                self.assertLessEqual(set(new[table]['cols']), schema)
        old_rows = {}
        for table, key in KEYS.items():
            old_rows[table], dup = unique(rows(old, table), key)
            self.assertLess(dup, len(old_rows[table]) // 10, f'{table}: {dup} keys twice in the old data')
            insert(db, table, old_rows[table])
        before = {t: keyed(db, t) for t in KEYS}
        db.bbs_bid_backfill()
        for table, key in KEYS.items():
            have = keyed(db, table)
            on_top = [r for r in unique(rows(new, table), key)[0] if r[key] not in have]
            insert(db, table, on_top)
            after = keyed(db, table)
            with self.subTest(table=table):
                changed = [k for k, r in before[table].items() if after.get(k) != r]
                self.assertEqual(changed[:5], [], f'{len(changed)} old rows changed or lost')
                self.assertEqual(len(after), len(before[table]) + len(on_top))
                self.assertEqual(len(before[table]), len(old_rows[table]))


if __name__ == '__main__':
    unittest.main()
