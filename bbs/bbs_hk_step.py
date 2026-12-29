"""
BBS housekeeping: the night step (doc/protokolle/bbs_housekeeping.md 1; audit A7). DEV-Core's night job
(core/db_nightjob.py) calls BBS.housekeeping_night(); this module does the work around bbs_hk_run.run:

* waits while a forward session runs (at most FWD_WAIT_MAX, stop checked), else the night is 'skipped';
* runs the portions on the DB of the BBS, the archive in data/bbs/archive (0700, files 0600);
* keeps the last result in data/bbs/hk_state.json (0600, atomic) for the facade bbs.hk_status;
* the result line for BBS_LOG; a sysop PN only for the dry run report (the first night, then once a week while
  the dry run lasts - the numbers change every night, no daily mail) and on an error.
No Tk.
"""
import json
import os
import tempfile
import time
from datetime import datetime

from bbs import bbs_hk_run, bbs_housekeeping as hk

FWD_WAIT_MAX = 30 * 60
FWD_WAIT_STEP = 30
REPORT_EVERY = 7 * 86400
STATE_FILE = 'hk_state.json'
STATE_KEYS = ('last_run', 'last_result', 'dry_run', 'report_numbers', 'report_ts', 'confirmed_ts')


def bbs_dir(data_path: str) -> str:
    """ data/bbs (0700), made when data exists; '' when data is missing (moved while PoPT runs) """
    base = os.path.join(data_path, 'bbs')
    if not os.path.isdir(base):
        if not os.path.isdir(data_path):
            return ''
        try:
            os.mkdir(base, 0o700)
        except FileExistsError:
            pass                                    # made meanwhile
        except OSError:
            return ''
    return base


def load_state(folder: str) -> dict:
    try:
        with open(os.path.join(folder, STATE_FILE), encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: data[k] for k in STATE_KEYS if isinstance(data, dict) and k in data}


def save_state(folder: str, state: dict) -> bool:
    if not folder:
        return False
    fd, tmp = tempfile.mkstemp(prefix='.hk_state_', suffix='.tmp', dir=folder)     # 0600
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({k: state[k] for k in STATE_KEYS if k in state}, f)
        os.replace(tmp, os.path.join(folder, STATE_FILE))
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass                                    # gone already; the old state stays
        return False


def is_local_of(own_call: str):
    """ a PN to a user of this box: no target box, or the target box is this box """
    own = str(own_call or '').upper().split('-')[0]

    def is_local(row) -> bool:
        to_bbs = str(row.get('to_bbs') or '').strip().upper()
        return not to_bbs or to_bbs.split('.')[0].split('-')[0] == own
    return is_local


def result_line(report: dict) -> str:
    if report.get('skipped'):
        return 'BBS housekeeping: skipped (forward session running)'
    mode = 'dry run' if report.get('dry_run') else 'run'
    text = (f"BBS housekeeping {mode}: {report.get('expired', 0)} expired, {report.get('final', 0)} final, "
            f"{report.get('archived', 0)} archived, {report.get('purged', 0)} deleted, "
            f"{report.get('seen', 0)} clocks started, {report.get('released', 0)} released, "
            f"{report.get('returned', 0)} returned, "
            f"{report.get('portions', 0)} portions")
    if report.get('kept_no_archive'):
        text += f", {report['kept_no_archive']} kept (no archive)"
    if report.get('error'):
        text += f", error {report['error']}"
    elif not report.get('done'):
        text += ', rest next night'
    return text


# never released by time: a mail without CRC (R37); a private mail heard in the passive forward - not meant for us,
# a release after n hours would forward someone else's PN by itself (SECURITY>BBS-129 SOLL 1). The sysop's own
# hold rule (rule:<n>) and NOROUTE may go after n hours, as in FBB (the NOROUTE block still holds when routing)
NEVER_RELEASE = ('no_crc', 'passive_pn')


def holdtime(hold, cfg: dict, now: datetime, real: bool) -> int:
    """ HOLDTIME (spec 3, hk_hold_hours, 0 = off): held mails older than n hours are released ('H' -> '$', the
        next forward run routes them) by 'system' via HOLDTIME, in the hold log. -> how many (would be) released """
    hours = cfg.get('hk_hold_hours') or 0
    if not hours or hold is None:
        return 0
    from bbs.bbs_hold import ACT_RELEASE, VIA_HOLDTIME
    limit = now.timestamp() - hours * 3600
    due = [r['bid'] for r in hold.list(1000) if r.get('bid') and r.get('reason') not in NEVER_RELEASE
           and r.get('rx_ts') and float(r['rx_ts']) <= limit]
    if not real or not due:
        return len(due)
    return len(hold.apply(due, ACT_RELEASE, 'system', VIA_HOLDTIME) or ())


def _wait_fwd(fwd_busy, should_stop, sleep) -> bool:
    """ True when no forward session runs (now or within FWD_WAIT_MAX) """
    waited = 0
    while fwd_busy():
        if waited >= FWD_WAIT_MAX or (should_stop is not None and should_stop()):
            return False
        sleep(FWD_WAIT_STEP)
        waited += FWD_WAIT_STEP
    return True


def night(db, cfg, data_path: str, own_call: str, now: datetime = None, should_stop=None, pace=None,
          fwd_busy=lambda: False, notify=None, sleep=time.sleep, hold=None, noroute=None) -> dict:
    """ one night step -> report (bbs_hk_run.run's, plus skipped). notify(topic, text): the sysop PN.
        noroute(row) -> bool: the return of a PN without a way (spec 5, only with hk_noroute_return_days) """
    cfg = hk.merged(cfg)
    now = now or datetime.now()
    if not cfg['hk_on']:
        return dict(done=True, off=True)
    if not _wait_fwd(fwd_busy, should_stop, sleep):
        return dict(skipped=True, dry_run=bool(cfg['hk_dry_run']))
    folder = bbs_dir(data_path)
    archive_dir = os.path.join(folder, 'archive') if folder else ''
    report = bbs_hk_run.run(db, cfg, now, is_local_of(own_call), archive_dir, should_stop, pace,
                            noroute if cfg['hk_noroute_return_days'] else None)
    try:
        report['released'] = holdtime(hold, cfg, now, not cfg['hk_dry_run'])
    except Exception as ex:                     # the DB rolled back; the run itself counts
        report['released'] = 0
        report['error'] = report.get('error') or type(ex).__name__
    state = load_state(folder) if folder else {}
    state.update(last_run=now.strftime('%Y-%m-%d %H:%M:%S'), dry_run=report['dry_run'],
                 last_result={k: report.get(k) for k in bbs_hk_run.STAGES + ('released', 'portions', 'done', 'error')})
    if notify is not None:
        numbers = [report.get(k, 0) for k in ('expired', 'final', 'seen')]
        stamp = now.timestamp()
        if report.get('error'):
            notify('BBS housekeeping', result_line(report))
        elif report['dry_run'] and stamp - float(state.get('report_ts') or 0) >= REPORT_EVERY:
            notify('BBS housekeeping dry run', result_line(report))
            state.update(report_numbers=numbers, report_ts=stamp)
    save_state(folder, state)
    return report
