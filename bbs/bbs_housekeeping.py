"""
BBS housekeeping rules (audit A7, spec doc/protokolle/bbs_housekeeping.md; KOORDINATION>BBS-247, SECURITY>BBS-127).

Pure functions only: no Tk, no network, no DB. They decide WHICH mail expires WHEN; the night-job step, the portions
and the SQL (DEV-DB, sql_db/db_bbs_hk.py) use them. A mail is a dict of the columns the selection reads
(see mail_view): typ, flag, new, rx_time, to_call, from_call, to_bbs, subject, header, local, fwd_done, open_q,
marked.

Settings: POPT_CFG BBS key 'bbs_hk_cfg' (dict); missing keys come from HK_DEFAULTS (user decisions 29.12.).
"""
import fnmatch
import re
from datetime import datetime, timedelta

from cfg.constant import SQL_TIME_FORMAT

DAY_MAX = 3650
RULES_MAX = 50
RULE_VALUE_MAX = 40                 # SECURITY>BBS-127 SOLL 4: fixed text or wildcard, never a regex
RULE_MATCH = ('to', 'from', 'at', 'subject')

HK_DEFAULTS = dict(
    hk_on=True,
    hk_dry_run=True,                # until the sysop confirms (spec 1)
    hk_pn_read_days=90,
    hk_pn_unread_days=180,
    hk_pn_fwd_days=30,
    hk_bl_days=60,
    hk_rules=[],
    hk_lifetime=True,
    hk_lifetime_max=365,
    hk_lifetime_min_pn=7,           # SECURITY KANN 2
    hk_hold_hours=0,                # HOLDTIME off
    hk_noroute_return_days=0,       # return of a PN without a way: off
    hk_return_lines=10,
    hk_return_per_day=20,           # SECURITY KANN 1
    hk_trash_days=14,
    hk_archive=True,
    hk_archive_keep=24,
    hk_portion=200,
    hk_max_portions=50,
)
# key -> (low, high) for the numbers
RANGES = dict(
    hk_pn_read_days=(0, DAY_MAX), hk_pn_unread_days=(0, DAY_MAX), hk_pn_fwd_days=(0, DAY_MAX),
    hk_bl_days=(0, DAY_MAX), hk_lifetime_max=(1, DAY_MAX), hk_lifetime_min_pn=(0, 365), hk_hold_hours=(0, 24 * 365),
    hk_noroute_return_days=(0, 365), hk_return_lines=(0, 50), hk_return_per_day=(0, 200), hk_trash_days=(0, DAY_MAX),
    hk_archive_keep=(1, 240), hk_portion=(10, 1000), hk_max_portions=(1, 500),
)
BOOLS = ('hk_on', 'hk_dry_run', 'hk_lifetime', 'hk_archive')
# flags never expired by age (spec 2): held, draft; mails with open queue rows / marks are checked by the caller's
# fields open_q / marked
NEVER_FLAGS = ('H', 'E')
GONE_FLAGS = ('DL', 'X')
_LT_RE = re.compile(r'\bLT:(\d{1,4})\b')


def merged(cfg) -> dict:
    """ bbs_hk_cfg with the defaults for missing keys; a value of the wrong type falls back to the default """
    out = dict(HK_DEFAULTS)
    for key, value in (cfg if isinstance(cfg, dict) else {}).items():
        if key not in HK_DEFAULTS:
            continue
        default = HK_DEFAULTS[key]
        if isinstance(default, bool):
            if isinstance(value, bool):
                out[key] = value
        elif isinstance(default, int):
            if isinstance(value, int) and not isinstance(value, bool):
                low, high = RANGES[key]
                out[key] = value if low <= value <= high else default
        elif key == 'hk_rules':
            out[key] = [r for r in value if not rule_errors(r)][:RULES_MAX] if isinstance(value, list) else []
    return out


def rule_errors(rule) -> list:
    """ errors of one special lifetime rule {match, value, days} as (field, string_tab key, value) """
    if not isinstance(rule, dict):
        return [('hk_rules', 'bbs_err_choice', rule)]
    errors = []
    if rule.get('match') not in RULE_MATCH:
        errors.append(('hk_rules.match', 'bbs_err_choice', rule.get('match')))
    value = rule.get('value')
    if not isinstance(value, str) or not value.strip() or len(value) > RULE_VALUE_MAX:
        errors.append(('hk_rules.value', 'bbs_err_range', value))
    days = rule.get('days')
    if not isinstance(days, int) or isinstance(days, bool) or not 0 <= days <= DAY_MAX:
        errors.append(('hk_rules.days', 'bbs_err_range', days))
    return errors


def check_cfg(cfg) -> list:
    """ every error of a bbs_hk_cfg (for GUI, CLI, Web, wizard); [] = good. Unknown keys are errors. """
    if not isinstance(cfg, dict):
        return [('bbs_hk_cfg', 'bbs_err_choice', cfg)]
    errors = []
    for key, value in cfg.items():
        if key not in HK_DEFAULTS:
            errors.append((key, 'bbs_err_choice', key))
        elif key in BOOLS:
            if not isinstance(value, bool):
                errors.append((key, 'bbs_err_choice', value))
        elif key == 'hk_rules':
            if not isinstance(value, list) or len(value) > RULES_MAX:
                errors.append((key, 'bbs_err_range', len(value) if isinstance(value, list) else value))
            else:
                for rule in value:
                    errors += rule_errors(rule)
        else:
            low, high = RANGES[key]
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                errors.append((key, 'bbs_err_range', value))
    return errors


def lt_days(header):
    """ LT:nnn of the R: lines (OpenBCM), the one of the lowest (oldest) line that has one; None without """
    if isinstance(header, bytes):
        header = header.decode('ASCII', 'ignore')
    found = None
    for line in str(header or '').splitlines():
        if not line.startswith('R:'):
            continue
        hit = _LT_RE.search(line)
        if hit:
            found = int(hit.group(1))          # later lines are older: the last hit is the origin's
    return found


def _rule_field(mail: dict, match: str) -> str:
    return str({'to': mail.get('to_call'), 'from': mail.get('from_call'), 'at': mail.get('to_bbs'),
                'subject': mail.get('subject')}.get(match) or '').upper()


def rule_days(mail: dict, rules):
    """ the days of the first matching rule (fnmatch, case ignored, never a regex), None without a hit """
    for rule in rules or ():
        if rule_errors(rule):
            continue
        if fnmatch.fnmatchcase(_rule_field(mail, rule['match']), rule['value'].strip().upper()):
            return rule['days']
    return None


def lifetime_days(mail: dict, cfg: dict):
    """ days a mail lives before X, None = never by age. cfg: merged(). Order: never-flags / open queue / marks,
        rule, LT: (cut to [min_pn for a local PN, max]), then the base lifetime of its kind. 0 = never. """
    flag = str(mail.get('flag') or '')
    if flag in NEVER_FLAGS or flag in GONE_FLAGS or mail.get('open_q') or mail.get('marked'):
        return None
    days = rule_days(mail, cfg['hk_rules'])
    typ = str(mail.get('typ') or '').upper()
    local_pn = typ == 'P' and bool(mail.get('local'))
    if days is None and cfg['hk_lifetime']:
        lt = lt_days(mail.get('header'))
        if lt:
            days = min(lt, cfg['hk_lifetime_max'])
            if local_pn:
                days = max(days, cfg['hk_lifetime_min_pn'])
    if days is None:
        if typ == 'B':
            days = cfg['hk_bl_days']
        elif typ == 'P' and local_pn:
            days = cfg['hk_pn_unread_days'] if mail.get('new') else cfg['hk_pn_read_days']
        elif typ == 'P' and mail.get('fwd_done'):
            days = cfg['hk_pn_fwd_days']
        else:
            return None                             # a PN still on its way, NTS, unknown: never by age
    return days or None


def _when(rx_time):
    if isinstance(rx_time, datetime):
        return rx_time
    try:
        return datetime.strptime(str(rx_time or '')[:19], SQL_TIME_FORMAT)
    except ValueError:
        return None


def expired(mail: dict, cfg: dict, now: datetime) -> bool:
    """ True when the mail goes to X now (rx_time older than its lifetime); a bad rx_time never expires """
    days = lifetime_days(mail, cfg)
    when = _when(mail.get('rx_time'))
    return bool(days) and when is not None and when + timedelta(days=days) <= now


def final_due(flag: str, since, cfg: dict, now: datetime) -> bool:
    """ X / DL mails: the final stage (archive + delete) after hk_trash_days since they got the flag; 0 = never """
    days = cfg['hk_trash_days']
    when = _when(since)
    return str(flag) in GONE_FLAGS and bool(days) and when is not None and when + timedelta(days=days) <= now
