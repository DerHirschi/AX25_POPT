"""
Write facade of the message center (PRIO 86, GUI>BBS-53/54, KOORDINATION go): thin wrappers around what the old
MSG center windows call today, so that window can go (F6). Imported by the GUI as
bbs_center_facade.BbsCenterWrite(get_bbs).

Rules:
* called from the window's worker thread only, never from the Tk thread (DB calls);
* every method returns (ok, text): text is '' or a short English reason for the log/status line; save_draft and
  save_template return (True, mid) on success;
* nothing is deleted for good: incoming mails go to the trash (BBSMailTrash, logged, restorable), own mails and
  queue entries get flag 'DL' as in the old window, held mails go through BBSHold (logged);
* marks only with the prefix MC: (pms_in_mark, beside the PF_HEARD: marks of the passive forward, which this
  class never touches);
* sending is no row menu action (user rule N5): send_now / dequeue are only called after the window asked.
"""
import logging

from bbs import bbs_attach as attach
from bbs.bbs_charset import display_addr
from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

MARK_PREFIX = 'MC:'
MARKS = ('I', 'A')                  # important, archived ('R' answered: stage 2)
KEYS_MAX = 50                       # = bbs_trash.APPLY_MAX: one action at most this many mails
FIELD_MAX = {'to_call': 10, 'to_bbs': 40, 'subject': 100}
TYPS = ('P', 'B')
IN_FOLDERS = ('pms_in', 'pms_bl', 'bbs_pn', 'bbs_bl', 'important', 'archive')
READ_ALL_FOLDERS = ('pms_in', 'pms_bl', 'bbs_pn', 'bbs_bl')     # 'Mark all as read' (GUI-179)
OUT_FOLDERS = ('outbox', 'sent')
SV_FOLDERS = ('drafts', 'templates')
SV_FLAGS = ('E', 'VL')              # a draft or template may be overwritten, a mail in the forward never


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode('latin-1', 'ignore')
    return '' if value is None else str(value)


def _keys(keys) -> list:
    if isinstance(keys, (str, bytes, int)) or keys is None:
        keys = [keys] if keys not in (None, '') else []
    return list(dict.fromkeys(k for k in keys if k not in (None, '')))


def _mids(keys) -> list:
    return [k for k in _keys(keys) if isinstance(k, int) and not isinstance(k, bool) and k > 0]


class BbsCenterWrite:
    """ get_bbs: function returning the running BBS or None. own_calls: function returning the local sysop calls
        (default: station configs with the SYSOP CLI). """

    def __init__(self, get_bbs, own_calls=None):
        self._get_bbs = get_bbs
        self._own_calls = own_calls

    # ------------------------------------------------------------------ guards
    def _do(self, name: str, fnc, *args):
        try:
            return fnc(*args)
        except Exception as ex:     # noqa: BLE001  fail closed: the action reports 'failed', the window stays
            log_throttled(logger, logging.ERROR, ('bbs_center_write', name, type(ex).__name__),
                          f'BBS message center: {name} failed ({type(ex).__name__})')
            return False, f'{name} failed'

    def _bbs(self):
        bbs = self._get_bbs() if callable(self._get_bbs) else None
        if bbs is None:
            raise LookupError('no BBS')
        return bbs

    def _db(self):
        db = self._bbs().get_db()
        if db is None:
            raise LookupError('no database')
        return db

    def _calls(self) -> list:
        if callable(self._own_calls):
            calls = self._own_calls()
        else:
            from cfg.constant import CLI_TYP_SYSOP
            from cfg.popt_config import POPT_CFG
            calls = POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP)
        return [str(c).strip().upper().split('-')[0] for c in list(calls or []) if str(c or '').strip()]

    def _by(self) -> str:
        """ the sysop's call for the logs (hold / trash), 'GUI' if none """
        calls = self._calls()
        return calls[0] if calls else 'GUI'

    @staticmethod
    def _too_many(keys):
        return (False, f'at most {KEYS_MAX} mails at once') if len(keys) > KEYS_MAX else None

    # ------------------------------------------------------------------ marks / read state
    def set_flag(self, bid, mark: str, on: bool):
        """ mark 'I' (important) or 'A' (archived) of an incoming mail on or off """
        return self._do('set_flag', self._set_flag, _text(bid).strip(), str(mark or '').strip().upper(), bool(on))

    def _set_flag(self, bid, mark, on):
        if not bid or mark not in MARKS:
            return False, 'unknown mark' if bid else 'no BID'
        db = self._db()
        full = MARK_PREFIX + mark
        done = db.bbs_mark_set(bid, full, on)      # DEV-DB: only MC: marks, PF_HEARD: never
        return (True, '') if done else (False, 'mail not found')

    def set_new(self, bid, on: bool):
        """ an incoming mail unread (on) or read """
        return self._do('set_new', self._set_new, _text(bid).strip(), bool(on))

    def _set_new(self, bid, on):
        if not bid:
            return False, 'no BID'
        return (True, '') if self._db().bbs_set_in_msg_new(bid, on) else (False, 'mail not found')

    def all_read(self, folder: str):
        """ every unread mail of an incoming folder read (GUI-179, 'Mark all as read'): exactly the mails the
            folder shows (bbs_center_facade._in_parts) -> (True, count) """
        return self._do('all_read', self._all_read, folder)

    def _all_read(self, folder):
        from bbs.bbs_center_facade import BbsCenterRead, IN_HIDDEN
        if folder not in READ_ALL_FOLDERS:
            return False, 'unknown folder'
        db = self._db()
        parts, marked, unmarked = BbsCenterRead._in_parts(folder, self._calls(), None, {})
        count = 0
        for typ, to_call in parts:
            got = db.bbs_web_in_set_read(typ, to_call=to_call, exclude_flags=IN_HIDDEN, marked=marked,
                                         unmarked=unmarked)
            if got is None:
                return False, 'all_read failed'
            count += got
        return True, count

    # ------------------------------------------------------------------ drafts / templates
    def save_draft(self, row: dict):
        """ row: from_call, to_call, to_bbs, typ (P/B), subject, msg (bytes or str), mid (to overwrite a draft or
            template of the own calls). -> (True, mid) """
        return self._do('save_draft', self._save, row, 'E')

    def save_template(self, row: dict):
        """ as save_draft, saved with flag VL: never in the queue (the forward insert takes only E/F) """
        return self._do('save_template', self._save, row, 'VL')

    def _base(self, bbs, row):
        """ -> (message struct without subject/msg, '') or (None, reason): sender an own call, type, receiver,
            BBS call and region set """
        calls = self._calls()
        sender = _text(row.get('from_call')).strip().upper()
        if not sender or sender.split('-')[0] not in calls:
            return None, 'sender is no own call'
        typ = _text(row.get('typ') or 'P').strip().upper()
        if typ not in TYPS:
            return None, 'unknown type'
        to_call = _text(row.get('to_call')).strip().upper()[:FIELD_MAX['to_call']]
        if not to_call:
            return None, 'no receiver'
        pms_cfg = bbs.get_pms_cfg() or {}
        bbs_call = _text(pms_cfg.get('user')).strip().upper()
        regio = _text(pms_cfg.get('regio')).strip().upper()
        if not bbs_call or not regio:
            return None, 'BBS call or region not set'
        from bbs.bbs_constant import GET_MSG_STRUC
        return dict(GET_MSG_STRUC(), sender=sender, sender_bbs=f'{bbs_call}.{regio}', receiver=to_call,
                    recipient_bbs=_text(row.get('to_bbs')).strip().upper()[:FIELD_MAX['to_bbs']],
                    message_type=typ), ''

    def _save(self, row, flag):
        row = dict(row or {})
        bbs = self._bbs()
        calls = self._calls()
        msg_struc, reason = self._base(bbs, row)
        if msg_struc is None:
            return False, reason
        msg = row.get('msg', b'')
        if isinstance(msg, str):
            msg = msg.replace('\r\n', '\r').replace('\n', '\r').encode('utf-8', 'ignore')
        msg_struc.update(subject=display_addr(row.get('subject') or '')[:FIELD_MAX['subject']] or '',
                         msg=bytes(msg or b''))
        mid = row.get('mid')
        db = self._db()
        if mid not in (None, '', 0):
            if isinstance(mid, bool) or not isinstance(mid, int):
                return False, 'bad MID'
            old = bbs.get_sv_msg_fm_BID(mid) or {}
            if old.get('mid') != mid or _text(old.get('flag')) not in SV_FLAGS \
                    or _text(old.get('from_call')).upper().split('-')[0] not in calls:
                return False, 'not an own draft or template'
            msg_struc['mid'] = mid
            if not bbs.update_msg(msg_struc):
                return False, 'not saved'
        else:
            mid = bbs.new_msg(msg_struc)
            if not mid:
                return False, 'not saved'
        if not db.bbs_set_out_flag_by_MID(mid, flag):
            return False, 'flag not set'
        return True, mid

    # ------------------------------------------------------------------ attachments (PRIO 88)
    def send_7plus(self, row: dict):
        """ Stage 1: files as 7PLUS parts, one PN per part (bbs_attach). row: from_call, to_call, to_bbs, typ
            ('P' or 'B': R69, a bulletin with the limits of bbs_attach.BL_LIMITS and a day limit per sender),
            paths (list of files) or path, or files ([(name, bytes)]) or
            name + data, zip (default True: pack before coding, several files always), prefix (text in front of
            the subject), home_bbs (a partner; empty or AUTO: the routing decides). The window asked before.
            -> (key, [mids]): key bbs_7p_ok, or a bbs_7p_* reason; bbs_7p_partial with the parts that went """
        key, mids = self._do('send_7plus', self._send_7plus, dict(row or {}))
        return (key, mids) if str(key).startswith('bbs_7p_') else (attach.FAILED, [])

    def _send_7plus(self, row):
        bbs = self._bbs()
        base, reason = self._base(bbs, row)
        if base is None:
            logger.warning(f'BBS message center: 7plus not sent ({reason})')
            return attach.FAILED, []
        bulletin = base['message_type'] == 'B'
        pms_cfg = bbs.get_pms_cfg() or {}
        if bulletin:
            day = attach.bl_day_count(bbs)
            if day.used(base['sender']) >= attach.bl_limit(pms_cfg, 'attach_bl_day_max'):
                logger.warning(f"BBS message center: 7plus bulletin of {base['sender']} refused (day limit)")
                return attach.BL_DAY, []
        try:
            name, data = attach.pack(self._attach_files(row), use_zip=row.get('zip', True) is not False)
            parts = attach.plan(data, name, prefix=_text(row.get('prefix')))
            if bulletin:
                attach.bl_check(pms_cfg, parts, len(data))
            else:
                attach.pn_check(bbs, pms_cfg, base['sender'], len(data))     # R71 BBS-170 (own calls free)
        except attach.AttachError as ex:
            return ex.args[0], []
        home_bbs = _text(row.get('home_bbs')).strip().upper().split('.')[0]
        key, mids = attach.queue(bbs, base, parts, '' if home_bbs == 'AUTO' else home_bbs)
        if bulletin and mids:
            day.add(base['sender'])     # a sending that put parts on the air counts (also partial)
        elif mids:
            attach.pn_add(bbs, base['sender'], len(data))
        return key, mids

    @staticmethod
    def _attach_files(row) -> list:
        """ [(name, bytes)] from paths / path / files / name + data; AttachError(key) """
        paths = row.get('paths') or ([row['path']] if row.get('path') else [])
        if paths:
            if isinstance(paths, (str, bytes)) or len(paths) > attach.MAX_FILES:
                raise attach.AttachError(attach.TOO_MANY if not isinstance(paths, (str, bytes)) else attach.NO_FILE)
            files, left = [], attach.MAX_INPUT
            for path in paths:
                name, data = attach.read_file(path, max_size=left)
                left -= len(data)
                files.append((name, data))
            return files
        files = row.get('files')
        if files is None:
            files = [(_text(row.get('name')).strip() or 'unnamed', row.get('data'))]
        out = []
        for name, data in list(files):
            if not isinstance(data, (bytes, bytearray, memoryview)):
                raise attach.AttachError(attach.NO_FILE)
            out.append((_text(name).strip() or 'unnamed', bytes(data)))
        return out

    # ------------------------------------------------------------------ delete / restore
    def delete(self, folder: str, keys):
        """ to the trash (incoming, restorable), flag DL (own mails, drafts, templates), discard (hold: BIDs) """
        return self._do('delete', self._delete, folder, _keys(keys))

    def _delete(self, folder, keys):
        if self._too_many(keys):
            return self._too_many(keys)
        bbs = self._bbs()
        if folder == 'hold':
            from bbs.bbs_hold import ACT_DISCARD, VIA_GUI
            done = bbs.get_hold().apply([_text(k) for k in keys], ACT_DISCARD, self._by(), VIA_GUI)
            return (True, '') if done else (False, 'nothing discarded')
        mids = _mids(keys)
        if not mids:
            return False, 'no mail'
        if folder in IN_FOLDERS:
            bids = self._in_bids(mids)
            from bbs.bbs_trash import ACT_TRASH, VIA_GUI
            done = bbs.get_mail_trash().apply(bids, ACT_TRASH, self._by(), VIA_GUI) if bids else []
            return (True, '') if done else (False, 'nothing moved to the trash')
        if folder in OUT_FOLDERS + SV_FOLDERS:
            calls = self._calls()
            bids, svs = [], []
            for mid in mids:
                data = bbs.get_sv_msg_fm_BID(mid) or {}
                if data.get('mid') != mid or _text(data.get('from_call')).upper().split('-')[0] not in calls:
                    continue                            # only own mails
                flag = _text(data.get('flag'))
                if folder in SV_FOLDERS and flag in SV_FLAGS:
                    svs.append(mid)
                elif folder in OUT_FOLDERS and flag not in SV_FLAGS and data.get('bid'):
                    bids.append(_text(data.get('bid')))
            for mid in svs:
                bbs.del_sv_by_MID(mid)
            if bids:
                bbs.del_out_by_BID_list(bids)
            return (True, '') if (svs or bids) else (False, 'no own mail')
        return False, 'not in this folder'

    def _in_bids(self, mids) -> list:
        db = self._db()
        bids = []
        for mid in mids:
            for typ in ('P', 'B'):
                row = db.bbs_web_in_get(mid, typ, to_call=None, exclude_flags=('DL', 'H'))
                if row and row[0] == mid and row[1]:
                    bids.append(_text(row[1]))
                    break
        return bids

    def restore(self, keys):
        """ [(mid, 'IN')] back from the trash; own mails ('OUT') have no way back (the old window had none) """
        return self._do('restore', self._restore, _keys(keys))

    def _restore(self, keys):
        if self._too_many(keys):
            return self._too_many(keys)
        bbs = self._bbs()
        bids, expired = [], []
        for key in keys:
            if not isinstance(key, tuple) or len(key) != 2:
                continue
            mid, tag = key
            if tag != 'IN':
                return False, 'own mails cannot be restored'
            data = bbs.get_trash_msg_fm_BID(mid, tag='IN') or {}
            if _text(data.get('flag')) == 'X':          # A7: expired by the housekeeping, back to its flag before
                expired.append(mid)
            elif data.get('bid'):
                bids.append(_text(data.get('bid')))
        if not bids and not expired:
            return False, 'no mail'
        done = list(bbs.housekeeping_restore(expired, self._by())) if expired else []
        if bids:
            from bbs.bbs_trash import ACT_UNTRASH, VIA_GUI
            done += list(bbs.get_mail_trash().apply(bids, ACT_UNTRASH, self._by(), VIA_GUI) or [])
        return (True, '') if done else (False, 'nothing restored (not put there by the trash)')

    # ------------------------------------------------------------------ hold / queue / forward
    def release(self, bids):
        return self._do('release', self._release, _keys(bids))

    def _release(self, bids):
        if self._too_many(bids):
            return self._too_many(bids)
        from bbs.bbs_hold import ACT_RELEASE, VIA_GUI
        done = self._bbs().get_hold().apply([_text(b) for b in bids], ACT_RELEASE, self._by(), VIA_GUI)
        return (True, '') if done else (False, 'nothing released')

    def hold(self, bids):
        """ BBS-295 (b): mails with an open forward held by hand (bbs_hold_hand); (ok, text key): the first
            refusal's key (bbs_hbh_*) when one of them was not held """
        return self._do('hold', self._hold, _keys(bids))

    def _hold(self, bids):
        if self._too_many(bids):
            return self._too_many(bids)
        from bbs.bbs_hold import VIA_GUI
        from bbs import bbs_hold_hand as hh
        done = hh.hold(self._bbs(), [_text(b) for b in bids], self._by(), VIA_GUI)
        refused = [key for key in done.values() if key != hh.OK]
        if not done:
            return False, hh.REFUSE_NO_OPEN
        return (False, refused[0]) if refused else (True, '')

    def dequeue(self, fwd_ids):
        """ forward queue entries out (flag DL as the old window); the window asked before (N5) """
        return self._do('dequeue', self._dequeue, [_text(f) for f in _keys(fwd_ids)])

    def _dequeue(self, fwd_ids):
        if self._too_many(fwd_ids):
            return self._too_many(fwd_ids)
        if not fwd_ids:
            return False, 'no entry'
        self._bbs().del_fwd_q_by_FWD_ID(fwd_ids)
        return True, ''

    def reroute(self, fwd_id, partner: str):
        """ PRIO 86 stage B: this one waiting entry to another partner, once (BBS.reroute). (ok, key): key is a
            string key (bbs_reroute_* or bbs_rw_<reason> when the partner does not take it); the window asked """
        ok, key = self._do('reroute', self._reroute, _text(fwd_id).strip(), _text(partner).strip().upper())
        return (ok, key) if str(key).startswith('bbs_') else (False, 'bbs_reroute_failed')

    def _reroute(self, fwd_id, partner):
        if not fwd_id:
            return False, 'bbs_reroute_no_entry'
        if not partner:
            return False, 'bbs_reroute_no_partner'
        ok, key = self._bbs().reroute(fwd_id, partner)
        return bool(ok), key

    def send_now(self, partner: str):
        """ forward to this partner now (BBS.fwd_now: also while blocked or outside the call window) """
        return self._do('send_now', self._send_now, _text(partner).strip().upper())

    def _send_now(self, partner):
        if not partner:
            return False, 'no partner'
        bbs = self._bbs()
        if hasattr(bbs, 'fwd_start'):
            ok, reason = bbs.fwd_start(partner)              # KOORDINATION>BBS-83: the reason is a string key
            return (True, '') if ok else (False, reason)
        return (True, '') if bbs.fwd_now(partner) else (False, 'no forward started')
