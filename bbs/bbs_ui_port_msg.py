"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), Fern-GUI S2 order 6: the compose window (new message,
gui/bbs_gui/guiBBS_newMSG.py).

    bbs.compose_cfg     query     own BBS call, region and the home BBS list of the forward choice
    bbs.msg_save        command   saves the message (new, or the own draft again) and with send=True queues it for
                                  the forward; answers as event bbs_msg_saved(mid, sent) right before job_done
    bbs.template_save   command   saves the window's fields as template (BbsCenterWrite.save_template)

The window builds the fields as before (addresses, line breaks, CC); the core encodes the text, writes the DB
(slow: the worker thread) and queues. A mid given is saved again only if it is an own draft (flag E) of the
outbox; any other mid (a received mail answered or forwarded) gives a new message. Slow jobs run one after the
other, so the bbs_msg_saved right before a job's job_done is that job's (the window's SaveWatch relies on it).
All operator (calls and texts of the own station), local only.
Tk-free, imports only core.ui_port, the BBS and the standard library.
"""
import codecs

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

OFF = 'BBS is off'
TYPS = ('P', 'B')
CALL_MAX = 10                       # sender, receiver (call with SSID)
ADDR_MAX = 60                       # sender_bbs, recipient_bbs, cc_add, home_bbs (H addresses)
SUBJECT_MAX = 200
TEXT_MAX = 1000000                  # characters of one message
HOME_BBS_MAX = 100
MSG_FIELDS = {'sender': CALL_MAX, 'sender_bbs': ADDR_MAX, 'receiver': CALL_MAX, 'recipient_bbs': ADDR_MAX,
              'subject': SUBJECT_MAX, 'cc_add': ADDR_MAX, 'message_type': 1, 'encoding': 20, 'text': TEXT_MAX}
TEMPLATE_FIELDS = {'from_call': CALL_MAX, 'to_call': CALL_MAX, 'to_bbs': ADDR_MAX, 'typ': 1,
                   'subject': SUBJECT_MAX, 'msg': TEXT_MAX}


def _bbs(core):
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is None:
        raise JobFailed(OFF)
    return bbs


def _fields(value, allowed: dict) -> dict:
    """ only known text fields within their length; ValueError (refused) otherwise """
    if not hasattr(value, 'items'):
        raise ValueError('fields: a mapping')
    out = {}
    for key, text in value.items():
        if key not in allowed:
            raise ValueError(f'unknown field {key!r}')
        if not isinstance(text, str):
            raise ValueError(f'{key}: text')
        if len(text) > allowed[key]:
            raise ValueError(f'{key}: at most {allowed[key]} characters')
        out[key] = text
    return out


def _encoding(name: str) -> str:
    try:
        codecs.lookup(name)
    except LookupError:
        raise ValueError(f'unknown encoding {name!r}') from None
    return name


@query('bbs.compose_cfg', role='operator', local_only=True)
def _compose_cfg(core):
    """ {user, regio, home_bbs [..]}: the own BBS call and region (the sender address) and the home BBS of the
        forward choice; empty when the BBS is off """
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    cfg = (bbs.get_pms_cfg() or {}) if bbs is not None else {}
    return {'user': str(cfg.get('user') or ''), 'regio': str(cfg.get('regio') or ''),
            'home_bbs': [str(h) for h in (cfg.get('home_bbs') or [])][:HOME_BBS_MAX]}


def _own_draft(bbs, mid: int) -> bool:
    old = bbs.get_sv_msg_fm_BID(mid) or {}
    return old.get('mid') == mid and str(old.get('flag') or '') == 'E'


@command('bbs.msg_save', role='operator', slow=True, local_only=True, key='',
         args={'msg': dict, 'mid': (int, 0), 'send': (bool, False), 'home_bbs': (str, '')})
def _msg_save(core, msg, mid, send, home_bbs):
    """ msg {sender, sender_bbs, receiver, recipient_bbs, subject, cc_add, message_type P/B, encoding, text (lines
        with CR)}: saved (mid an own draft: that draft again; else new), event bbs_msg_saved(mid, sent=False);
        send: queued for the forward (home_bbs: 'AUTO' / '' or one of compose_cfg's home_bbs), then
        bbs_msg_saved(mid, sent=True). Fails 'not saved' / 'not queued' (the draft stays) """
    fields = _fields(msg, MSG_FIELDS)
    typ = fields.get('message_type', 'P').upper()
    if typ not in TYPS:
        raise ValueError(f'message_type one of {TYPS}')
    enc = _encoding(fields.get('encoding') or 'UTF-8')
    if mid < 0:
        raise ValueError('mid >= 0')
    if len(home_bbs) > ADDR_MAX:
        raise ValueError(f'home_bbs: at most {ADDR_MAX} characters')
    bbs = _bbs(core)
    if home_bbs not in ('', 'AUTO') and home_bbs not in ((bbs.get_pms_cfg() or {}).get('home_bbs') or []):
        raise JobFailed('unknown home BBS')
    from bbs.bbs_constant import GET_MSG_STRUC
    struc = GET_MSG_STRUC()
    struc.update({key: fields.get(key, '') for key in ('sender', 'sender_bbs', 'receiver', 'recipient_bbs',
                                                       'subject', 'cc_add')})
    struc.update(message_type=typ, msg=fields.get('text', '').encode(enc, 'ignore'))
    if mid and _own_draft(bbs, mid):
        struc['mid'] = mid
        if not bbs.update_msg(struc):
            raise JobFailed('not saved')
    else:
        mid = bbs.new_msg(struc)
        if not mid:
            raise JobFailed('not saved')
    mid = int(mid)
    core.ui_events.publish('bbs_msg_saved', mid=mid, sent=False)
    if not send:
        return
    if home_bbs in ('', 'AUTO'):
        queued = bbs.add_local_msg_to_fwd_by_id(mid)
    else:
        queued = bbs.add_local_msg_to_fwd_by_id(mid, home_bbs.split('.')[0])
    if not queued:
        raise JobFailed('not queued')
    core.ui_events.publish('bbs_msg_saved', mid=mid, sent=True)


@command('bbs.template_save', role='operator', slow=True, local_only=True, key='',
         args={'row': dict, 'mid': (int, 0)})
def _template_save(core, row, mid):
    """ row {from_call (an own call), to_call, to_bbs, typ, subject, msg}: saved as template (flag VL; mid: that
        own template again). Event bbs_msg_saved(mid, sent=False); fails with the writer's reason """
    fields = _fields(row, TEMPLATE_FIELDS)
    if mid < 0:
        raise ValueError('mid >= 0')
    bbs = _bbs(core)
    from bbs.bbs_center_write import BbsCenterWrite
    if mid:
        fields['mid'] = mid
    ok, got = BbsCenterWrite(lambda: bbs).save_template(fields)
    if not ok:
        raise JobFailed(str(got or 'not saved'))
    core.ui_events.publish('bbs_msg_saved', mid=int(got), sent=False)
