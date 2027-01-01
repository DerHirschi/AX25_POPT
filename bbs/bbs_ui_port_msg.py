"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md), Fern-GUI S2 order 6: the compose window (new message,
gui/bbs_gui/guiBBS_newMSG.py).

    bbs.compose_cfg     query     own BBS call, region and the home BBS list of the forward choice; attach_on and
                                    attach_types of the button "Attachment" (R69)
    bbs.msg_save        slow query  saves the message (new, or the own draft again) and with send=True queues it
                                    for the forward; the answer is job_done.result (KOORDINATION>BBS-114, R55)
    bbs.template_save   slow query  saves the window's fields as template (BbsCenterWrite.save_template); the
                                    answer is job_done.result like msg_save's (KOORDINATION>BBS-115, R55)
    bbs.footer_preview  query     PRIO 90: the mail footer a sent mail of this type gets (the window's grey
                                    preview, never part of its text): {text ('' when off), on}
    bbs.footer_info     query     R65 L7: what the settings build the preview of a changed form from - {ver, f,
                                    cs}: the station's version, built features, charset digit of that encoding

The window builds the fields as before (addresses, line breaks, CC); the core encodes the text, writes the DB
(slow: the worker thread) and queues. A mid given is saved again only if it is an own draft (flag E) of the
outbox - checked first and again in the DB's UPDATE (flag E only) -; any other mid (a received mail answered or
forwarded) gives a new message.

bbs.msg_save's answer (job_done of the asking client, its id the job id query() returned):
    ok True     saved. result {'mid': int, 'sent': bool, 'error': str}: mid the saved message; sent True when it
                was queued for the forward; error '' or 'not queued' (send=True but no partner took it: the
                message stays as draft mid, saving it again with that mid changes it)
    ok False    nothing saved, no result. error 'BBS is off', 'unknown home BBS', 'not saved' (the DB took no
                row, or the draft was given to the forward in between), or the reason of refused fields
                ('unknown field ...', 'subject: at most 200 characters', 'message_type one of ...',
                'unknown encoding ...', 'mid >= 0', 'home_bbs: at most 60 characters')
    Refused at once (QueryRefused, no job): from the network, role below operator, wrong argument types.
bbs.template_save answers the same way: ok True with result {'mid': the template, 'sent': False, 'error': ''};
ok False without result: 'BBS is off', the writer's reason ('not an own draft or template', 'not saved', 'flag
not set', 'bad MID', a field it refuses ...) or the reason of refused fields ('unknown field ...', 'mid >= 0').
The events bbs_msg_saved(mid, sent) still go out (after the save, after the queueing) for other windows; the
mid of the own save is the result's, never an event's.
All operator (calls and texts of the own station), local only.
Tk-free, imports only core.ui_port, the BBS and the standard library.
"""
import codecs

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
    """ {user, regio, home_bbs [..], attach_on, attach_types}: the own BBS call and region (the sender address),
        the home BBS of the forward choice; attach_on: files can be sent (bbs.attach_send), attach_types ['P'],
        ['P', 'B'] when the sysop allows bulletin files (attach_bl_day_max > 0). Empty / off when the BBS is off """
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    cfg = (bbs.get_pms_cfg() or {}) if bbs is not None else {}
    from bbs.bbs_attach import bl_limit
    types = (['P', 'B'] if bl_limit(cfg, 'attach_bl_day_max') > 0 else ['P']) if bbs is not None else []
    return {'user': str(cfg.get('user') or ''), 'regio': str(cfg.get('regio') or ''),
            'home_bbs': [str(h) for h in (cfg.get('home_bbs') or [])][:HOME_BBS_MAX],
            'attach_on': bbs is not None, 'attach_types': types}


ADDRESSEE_MAX = 12          # a call as the user DB keys it (UserDB.userdb_fields.CALL_MAX)


@query('bbs.addressee_charset', role='operator', local_only=True, args={'call': (str, '')})
def _addressee_charset(core, call):
    """ PRIO 211 (KOORDINATION>BBS-312, freigegeben 31.12.): {encoding, src} of the addressee's user DB entry for the
        compose window's Auto - Encoding and encoding_src (GCV-55: '' / sid / auto / manual), nothing else, read
        only. An unknown or invalid call (or any error) gives both empty; the call as the user DB keys it, its
        base call when the SSID has no entry (UserDB.get_entry) """
    out = {'encoding': '', 'src': ''}
    key = str(call or '').strip().upper()       # as the user DB keys it (UserDB.userdb_ui_port._call)
    if not key or len(key) > ADDRESSEE_MAX or not key.isascii() or not all(c.isalnum() or c == '-' for c in key):
        return out
    try:
        get_udb = getattr(core, 'get_userDB', None)
        udb = get_udb() if callable(get_udb) else None
        ent = udb.get_entry(key, add_new=False) if udb is not None else None
    except Exception:           # noqa: BLE001 - no user DB or a broken entry: both empty, nothing of it in the answer
        return out
    if ent:
        out['encoding'] = str(getattr(ent, 'Encoding', '') or '')
        out['src'] = str(getattr(ent, 'encoding_src', '') or '')
    return out


@query('bbs.footer_preview', role='operator', local_only=True, args={'typ': (str, 'P'), 'encoding': (str, 'UTF-8')})
def _footer_preview(core, typ, encoding):
    """ {text, on}: the block (lines with '\n') that bbs.msg_save(send=True) puts at the end of a mail of type typ
        (P/B) in that encoding; '' and on False when switched off (pms_footer). Only the station's own version,
        charset digit and built features (spec 2.2) - no address, no config value but the sysop's extra line """
    typ = str(typ or 'P').upper()
    if typ not in TYPS:
        from core.ui_port.queries import QueryRefused
        raise QueryRefused(f'bbs.footer_preview: typ one of {TYPS}')     # SECURITY>BBS-60 KANN 2: no repr in the log
    from bbs import bbs_footer_out
    from bbs.bbs_mail_footer import CR, wanted
    cfg = bbs_footer_out.config()
    block = bbs_footer_out.with_footer('', kind='user', typ=typ, enc=str(encoding or '')[:20], cfg=cfg)
    on = wanted(cfg, 'user', typ) and bool(block)
    return {'text': block.replace(CR, '\n') if on else '', 'on': on}


@query('bbs.footer_info', role='operator', local_only=True, args={'encoding': (str, 'UTF-8')})
def _footer_info(core, encoding):
    """ {ver, f, cs}: the parts of the block that are not config (spec 2.2) - also when the footer is off, so
        the settings show what would be added """
    from bbs import bbs_footer_out
    return {'ver': bbs_footer_out.VER, 'f': bbs_footer_out.features(),
            'cs': bbs_footer_out.cs_digit(b'', str(encoding or '')[:20])}


def _own_draft(bbs, mid: int) -> bool:
    old = bbs.get_sv_msg_fm_BID(mid) or {}
    return old.get('mid') == mid and str(old.get('flag') or '') == 'E'


@query('bbs.msg_save', role='operator', slow=True, local_only=True,
       args={'msg': dict, 'mid': (int, 0), 'send': (bool, False), 'home_bbs': (str, '')})
def _msg_save(core, msg, mid, send, home_bbs):
    """ msg {sender, sender_bbs, receiver, recipient_bbs, subject, cc_add, message_type P/B, encoding, text (lines
        with CR)}: saved (mid an own draft: that draft again; else new), event bbs_msg_saved(mid, sent=False);
        send: queued for the forward (home_bbs: 'AUTO' / '' or one of compose_cfg's home_bbs), then
        bbs_msg_saved(mid, sent=True). -> {mid, sent, error ''|'not queued'}; fails (nothing saved) 'not saved',
        'unknown home BBS', 'BBS is off' or the reason of refused fields (module text) """
    try:
        fields = _fields(msg, MSG_FIELDS)
        typ = fields.get('message_type', 'P').upper()
        if typ not in TYPS:
            raise ValueError(f'message_type one of {TYPS}')
        enc = _encoding(fields.get('encoding') or 'UTF-8')
        if mid < 0:
            raise ValueError('mid >= 0')
        if len(home_bbs) > ADDR_MAX:
            raise ValueError(f'home_bbs: at most {ADDR_MAX} characters')
    except ValueError as ex:        # the window's fields: a reason for it, not an error with a trace in the log
        raise JobFailed(str(ex)) from None
    bbs = _bbs(core)
    if home_bbs not in ('', 'AUTO') and home_bbs not in ((bbs.get_pms_cfg() or {}).get('home_bbs') or []):
        raise JobFailed('unknown home BBS')
    from bbs.bbs_constant import GET_MSG_STRUC
    struc = GET_MSG_STRUC()
    struc.update({key: fields.get(key, '') for key in ('sender', 'sender_bbs', 'receiver', 'recipient_bbs',
                                                       'subject', 'cc_add')})
    struc.update(message_type=typ, msg=fields.get('text', '').encode(enc, 'ignore'))
    plain = struc['msg']
    if send:
        # PRIO 90: the mail footer when it is sent (a draft saved only stays without it; the window shows the
        # footer as preview, never in its text)
        from bbs import bbs_footer_out
        struc['msg'] = bbs_footer_out.with_footer(plain, kind='user', typ=typ, enc=enc)
    if mid and _own_draft(bbs, mid):
        struc['mid'] = mid
        saved = bbs.update_msg(struc, flags=('E',))        # the DB checks again: a draft only (CORE>BBS-23)
        if not saved and struc['msg'] is not plain:
            struc['msg'] = plain                            # as new_own_msg: never lost for its footer (5.1)
            saved = bbs.update_msg(struc, flags=('E',))
        if not saved:
            raise JobFailed('not saved')
    else:
        mid = bbs.new_msg(struc)
        if not mid and struc['msg'] is not plain:
            struc['msg'] = plain                            # SECURITY>BBS-60 KANN 1: the same fallback
            mid = bbs.new_msg(struc)
        if not mid:
            raise JobFailed('not saved')
    mid = int(mid)
    core.ui_events.publish('bbs_msg_saved', mid=mid, sent=False)
    if not send:
        return {'mid': mid, 'sent': False, 'error': ''}
    if home_bbs in ('', 'AUTO'):
        queued = bbs.add_local_msg_to_fwd_by_id(mid)
    else:
        queued = bbs.add_local_msg_to_fwd_by_id(mid, home_bbs.split('.')[0])
    if not queued:
        if struc['msg'] is not plain:
            # BBS hunt R65: the mail stays a draft - as typed, without the footer (the window shows it as preview,
            # never in the text; a later send adds it again). A refused write leaves the stored text: the next
            # send replaces its block, the compose window strips it (compose_msg)
            bbs.update_msg(dict(struc, mid=mid, msg=plain), flags=('E',))
        return {'mid': mid, 'sent': False, 'error': 'not queued'}
    core.ui_events.publish('bbs_msg_saved', mid=mid, sent=True)
    return {'mid': mid, 'sent': True, 'error': ''}


@query('bbs.template_save', role='operator', slow=True, local_only=True, args={'row': dict, 'mid': (int, 0)})
def _template_save(core, row, mid):
    """ row {from_call (an own call), to_call, to_bbs, typ, subject, msg}: saved as template (flag VL; mid: that
        own template again). Event bbs_msg_saved(mid, sent=False); -> {mid, sent False, error ''}; fails (nothing
        saved) with the writer's reason or the reason of refused fields (module text) """
    try:
        fields = _fields(row, TEMPLATE_FIELDS)
        if mid < 0:
            raise ValueError('mid >= 0')
    except ValueError as ex:        # the window's fields: a reason for it, not an error with a trace in the log
        raise JobFailed(str(ex)) from None
    bbs = _bbs(core)
    from bbs.bbs_center_write import BbsCenterWrite
    if mid:
        fields['mid'] = mid
    ok, got = BbsCenterWrite(lambda: bbs).save_template(fields)
    if not ok:
        raise JobFailed(str(got or 'not saved'))
    core.ui_events.publish('bbs_msg_saved', mid=int(got), sent=False)
    return {'mid': int(got), 'sent': False, 'error': ''}
