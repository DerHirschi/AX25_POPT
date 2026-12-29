"""
BBS housekeeping H-3: one night run (doc/protokolle/bbs_housekeeping.md 1-2; audit A7).

Walks the candidates of DEV-DB (`sql_db/db_bbs_hk.py`, DB>BBS-31/33/34) in portions of `hk_portion`, at most
`hk_max_portions` a night, with a stop check and a pace hook between portions. Per mail:
- active and over its lifetime (bbs_housekeeping.expired) -> `X`;
- in `X` or `DL` for `hk_trash_days` (bbs_housekeeping.final_due) -> archive (when on) + purge; a `DL` without a
  clock start is noted once (`bbs_hk_seen`) and its clock starts that night.
The dry run counts the same and changes nothing. The archive is written before the purge; when it cannot be
written, the mails stay in X/DL and the report says so. No Tk, no thread of its own: the night-job step calls run().
"""
from datetime import datetime

from bbs import bbs_hk_archive, bbs_housekeeping as hk

ARCHIVE_READ = 50                   # bbs_hk_archive_rows reads at most 50 MSGIDs a call (DB>BBS-32)
STAGES = ('seen', 'expired', 'final', 'archived', 'purged', 'kept_no_archive', 'returned')


DB_NEEDS = ('bbs_hk_candidates', 'bbs_hk_seen', 'bbs_hk_expire', 'bbs_hk_archive_rows', 'bbs_hk_purge')   # DB>BBS-31/32


def possible(db) -> bool:
    """ the DB layer has every method the run uses (DEV-DB's part is picked) """
    return db is not None and all(callable(getattr(db, name, None)) for name in DB_NEEDS)

def mail_of(row: dict, is_local) -> dict:
    """ a candidate row of the DB -> the mail dict of bbs_housekeeping (fwd_done: queue rows, none open) """
    q_rows = row.get('q_rows') or 0
    return dict(typ=row.get('typ'), flag=row.get('flag'), new=row.get('new'), rx_time=row.get('rx_time'),
                to_call=row.get('to_call'), from_call=row.get('from_call'), to_bbs=row.get('to_bbs'),
                subject=row.get('subject'), header=row.get('header') or b'', local=bool(is_local(row)),
                fwd_done=bool(q_rows) and not row.get('open_q'), open_q=bool(row.get('open_q')),
                marked=bool(row.get('marked')))


def _clock(row: dict):
    """ when the final-stage clock started: X -> pms_in_hk.ts; DL -> the trash/discard log entry, else the row of
        bbs_hk_seen (hk_ts); None = not started yet """
    if row.get('flag') == 'X':
        return row.get('hk_ts')
    return row.get('trash_ts') or row.get('hk_ts')


def run(db, cfg, now: datetime = None, is_local=lambda row: False, archive_dir: str = '', should_stop=None,
        pace=None, noroute=None) -> dict:
    """ one night. db: the DB object with the bbs_hk_* methods; is_local(row) -> the PN went to a user of this box;
        noroute(row) -> True when the return of a PN without a way went out (spec 5; it keeps the once-per-BID
        memory and the day limit). -> report dict(dry_run, portions, done, stopped, error, <stage>: n) """
    cfg = hk.merged(cfg)
    now = now or datetime.now()
    report = dict(dry_run=bool(cfg['hk_dry_run']), portions=0, done=False, stopped=False, error='',
                  **{k: 0 for k in STAGES})
    if not cfg['hk_on']:
        report['done'] = True
        return report
    real = not cfg['hk_dry_run']
    after = 0
    while report['portions'] < cfg['hk_max_portions']:
        if should_stop is not None and should_stop():
            report['stopped'] = True
            break
        rows = db.bbs_hk_candidates(after_msgid=after, limit=cfg['hk_portion']) or []
        report['portions'] += 1
        try:
            _portion(db, cfg, now, rows, is_local, archive_dir, real, report, noroute)
        except Exception as ex:                      # the DB rolled back; the rest waits for the next night
            report['error'] = type(ex).__name__
            break
        if len(rows) < cfg['hk_portion']:
            report['done'] = True
            break
        after = rows[-1]['msgid']
        if pace is not None:
            pace()
    return report


def _portion(db, cfg, now, rows, is_local, archive_dir, real, report, noroute=None):
    seen, expire, final, back = [], [], [], []
    for row in rows:
        flag = row.get('flag')
        if flag in ('X', 'DL'):
            since = _clock(row)
            if since is None:
                if flag == 'DL':
                    seen.append(row['msgid'])
            elif hk.final_due(flag, since, cfg, now):
                final.append(row['msgid'])
        else:
            mail = mail_of(row, is_local)
            if hk.expired(mail, cfg, now):
                expire.append(row['msgid'])
            elif noroute is not None and hk.noroute_due(mail, cfg, now):
                back.append(row)
    report['seen'] += len(seen)
    report['expired'] += len(expire)
    report['final'] += len(final)
    if not real:
        report['returned'] += len(back)            # the dry run: how many would go back (no memory checked)
        return
    for row in back:
        if noroute(row):
            report['returned'] += 1
    if seen:
        db.bbs_hk_seen(seen, now)
    if expire:
        db.bbs_hk_expire(expire, now)
    if not final:
        return
    if cfg['hk_archive']:
        rows = []
        for n in range(0, len(final), ARCHIVE_READ):       # DB>BBS-32: at most 50 a call
            rows += db.bbs_hk_archive_rows(final[n:n + ARCHIVE_READ]) or []
        path = bbs_hk_archive.append_night(archive_dir, rows, now, cfg['hk_archive_keep']) \
            if archive_dir and len(rows) == len(final) else None
        if path is None:
            report['kept_no_archive'] += len(final)
            return
        report['archived'] += len(final)
    report['purged'] += len(db.bbs_hk_purge(final) or ())
