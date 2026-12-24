"""
S2 facade of the User-DB (core/ui_port/REGISTRIEREN.md; GUI>KOORDINATION-294 Q8): what the main window reads from
the User-DB, without touching USER_DB itself. The commands userdb.set_axip/set_typ/set_encoding are DEV-Core's
(core/ui_port/conn_port.py).

    query userdb.stations(calls)   {call: {name, typ, dist}} of up to STATIONS_MAX calls (monitor tree and lists);
                                   a call without entry is left out; dist in km, None when unknown
    query userdb.state()           {save_blocked}: the User-DB file could not be read at start, nothing is saved
                                   until the next start (startup notice of the main window, L5)
    query userdb.prmail(call)      the home BBS address (PRmail) of a call, of its base call for an SSID; '' if none
    query userdb.prmail_all()      the home BBS addresses of all SYSOP entries (new message: address list)

Read only, no entry is ever made. Tk-free.
"""
from core.ui_port.queries import query

STATIONS_MAX = 200          # calls per question (a monitor batch asks for a few dozen)
NAME_MAX = 20               # as PUBLIC_PERSONAL_FIELDS 'name'
TYP_MAX = 15


def _text(value, max_len: int) -> str:
    text = ''.join(ch if ch.isprintable() else ' ' for ch in str(value or ''))
    return ' '.join(text.split())[:max_len]


def _dist(value):
    try:
        km = float(value)
    except (TypeError, ValueError):
        return None
    return round(km, 1) if km > 0 else None         # 0 / -1: no distance known (own locator or theirs missing)


@query('userdb.stations', role='operator', args={'calls': list}, local_only=True)
def _stations(core, calls):
    """ {call: {name, typ, dist}} of the given calls (at most 200); calls without a User-DB entry are left out;
        name of the exact entry or its base call, dist in km or None """
    if len(calls) > STATIONS_MAX:
        raise ValueError(f'at most {STATIONS_MAX} calls')
    udb = core.get_userDB()
    out = {}
    for raw in calls:
        if not isinstance(raw, str) or not raw.strip() or not raw.isascii():
            continue
        call = raw.strip().upper()[:12]
        if call in out:
            continue
        ent = udb.get_entry(call, add_new=False)
        if not ent:
            continue
        out[call] = dict(name=_text(udb._personal(call, 'Name'), NAME_MAX), typ=_text(getattr(ent, 'TYP', ''), TYP_MAX),
                         dist=_dist(getattr(ent, 'Distance', None)))
    return out


@query('userdb.state', role='viewer', local_only=True)
def _state(core):
    """ {save_blocked}: True when the User-DB file could not be read at start (PoPT runs with an empty User-DB and
        saves nothing until the next start) """
    udb = core.get_userDB()
    return dict(save_blocked=getattr(udb, 'save_blocked', False) is True)


@query('userdb.prmail', role='operator', args={'call': str}, local_only=True)
def _prmail(core, call):
    """ the home BBS address (PRmail, e.g. CALL@BBS.#REG.CTRY.CONT) of a call: the exact entry, else its base
        call; '' when unknown (BBS>CORE-14: new message) """
    if not call.strip() or not call.isascii() or len(call) > 12:
        return ''
    return str(core.get_userDB().get_PRmail(call.strip().upper()) or '')


@query('userdb.prmail_all', role='operator', local_only=True)
def _prmail_all(core):
    """ the home BBS addresses of all SYSOP entries, as USER_DB.get_all_PRmail (address list of a new message) """
    return [str(x) for x in core.get_userDB().get_all_PRmail() if x]
