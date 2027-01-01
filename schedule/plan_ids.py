"""
Stable ids of planner entries (PRIO 69, schedule/planner.py; W2/W3 with DEV-Plan-Automation).

  beacon:<port>:<OWN>><DEST>     beacon task (beacon_key, the same key the automation rules use)
  aprs:<CALL>                    APRS beacon of that call
  fwd:<CALL>                     BBS forward (AutoConnect) to that partner
  automail:<subject hash>[#n]    AutoMail task; a second one with the same subject gets #2, ...
  rule:<rule id>                 automation rule (observe)
  job:<name>                     system job (observe), e.g. job:db_nightjob
  mailbeacon:<port>              MAIL beacon of the BBS (observe)
  cmd:<rule id>                  connect + command (F9, off by default)

Import direction: automation imports from here, never the other way (no cycle, test P-36).
Tk-free, Python 3.8, no imports from automation.
"""
import hashlib
import json

SOURCE_BEACON = 'beacon'
SOURCE_APRS = 'aprs_beacon'
SOURCE_FWD = 'bbs_fwd'
SOURCE_MAIL = 'automail'
SOURCE_AUTOMATION = 'automation'
SOURCE_SYSTEM = 'system'


def beacon_key(conf: dict) -> str:
    """ id of a beacon of the beacon settings (they have no own id): 'port:OWN>DEST' """
    return f"{conf.get('port_id', 0)}:{conf.get('own_call', '')}>{conf.get('dest_call', '')}".upper()


def beacon_eid(conf: dict) -> str:
    return 'beacon:' + beacon_key(conf)


def aprs_eid(from_call: str) -> str:
    return 'aprs:' + str(from_call or '').upper()


def fwd_eid(dest_call: str) -> str:
    return 'fwd:' + str(dest_call or '').upper()


def _short_hash(text: str) -> str:
    return hashlib.sha1(str(text).encode('utf-8', 'replace')).hexdigest()[:10]


def automail_eids(tasks: list) -> list:
    """ -> eid per AutoMail task, in order: automail:<hash of the subject>, the 2nd with the same subject #2 """
    seen, result = {}, []
    for task in tasks or []:
        subject = str(((task or {}).get('msg_conf') or {}).get('subject', ''))
        base = 'automail:' + _short_hash(subject)
        seen[base] = seen.get(base, 0) + 1
        result.append(base if seen[base] == 1 else f'{base}#{seen[base]}')
    return result


def plot_eid(name: str) -> str:
    """ PRIO 184 rest e: a plot export task (its name is unique, cfg/plot_export_cfg) """
    return f'plot:{name}'


def rule_eid(rule_id) -> str:
    return f'rule:{rule_id}'


def job_eid(name: str) -> str:
    return f'job:{name}'


def mailbeacon_eid(port_id) -> str:
    return f'mailbeacon:{port_id}'


def _canon(value):
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canon(v) for v in value]
    if isinstance(value, bytes):
        return value.decode('latin-1')
    return value


def conf_hash(conf) -> str:
    """ canonical hash of a plan/rule config: same content in another key order (or int vs str keys)
    gives the same hash; used by Planner.refresh() to keep the timing of unchanged entries """
    text = json.dumps(_canon(conf), sort_keys=True, default=str, ensure_ascii=True)
    return hashlib.sha1(text.encode('ascii')).hexdigest()
