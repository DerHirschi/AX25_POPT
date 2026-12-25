"""
PRIO 87 R7 (user decision N146, KOORDINATION R66): a suggestion of the route audit as a draft in the BBS settings
window. Tk-free; the window part is settings_draft.open_bbs_settings_draft and BBSSettingsMain.take_draft.

The hand-over form is the 'apply' dict of core/route_audit/rules.py:
    {'owner': 'bbs', 'action': 'pause_partner', 'args': {'partner': CALL}, 'undo_hint_key': ...}
    {'owner': 'bbs', 'action': 'route_rule', 'args': {'dest': CALL, 'region': H, 'partner': CALL}, ...}
Nothing is saved here or by the window: the draft only fills the form of the tab, the sysop checks it and saves
with OK / Save; Cancel (or closing) drops it, the config stays as it was.

    check(apply, pms_cfg) -> (draft, '') or (None, reason key)
        draft {'action', 'tab', 'partner', 'dest', 'region'}; the reasons are string keys (cfg/string_tab_bbs):
        bbs_draft_bad (no draft of the BBS, unknown action, missing arguments), bbs_draft_no_partner (route_rule
        without a partner: the audit knew no other one), bbs_draft_partner_unknown (not a partner of this box),
        bbs_draft_bad_dest (no BBS call, or the partner itself)
    pause_form(form) -> (form, changed)        pause_partner: noConnect on (no outgoing connect; the mails stay
                                               in the queue, the partner may still call us)
    route_form(form, dest) -> (form, changed)  route_rule: dest into 'known BBS behind this partner'
                                               (pn_fwd_bbs_out), out of its 'not' list, PN forward on
"""
import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)

OWNER = 'bbs'
PAUSE, ROUTE = 'pause_partner', 'route_rule'
TAB = {PAUSE: 'fwd_settings', ROUTE: 'routing_settings'}
PLACEHOLDER = 'NOCALL'
BAD, NO_PARTNER, UNKNOWN, BAD_DEST = ('bbs_draft_bad', 'bbs_draft_no_partner', 'bbs_draft_partner_unknown',
                                      'bbs_draft_bad_dest')
REASONS = (BAD, NO_PARTNER, UNKNOWN, BAD_DEST)
TEXT_MAX = 40


def _call(value) -> str:
    return str(value or '').strip().upper()[:TEXT_MAX]


def _base(call: str) -> str:
    return call.split('-')[0]


def check(apply, pms_cfg) -> tuple:
    """ the draft for the window, or (None, reason key) - then nothing opens or changes """
    if not isinstance(apply, dict) or apply.get('owner') != OWNER or apply.get('action') not in TAB:
        return None, BAD
    args = apply.get('args')
    if not isinstance(args, dict):
        return None, BAD
    action = apply['action']
    partner = _base(_call(args.get('partner')))
    if not partner:
        return None, NO_PARTNER
    partners = (pms_cfg or {}).get('fwd_bbs_cfg') or {}
    if partner == PLACEHOLDER or not isinstance(partners.get(partner), dict):
        return None, UNKNOWN
    dest, region = '', ''
    if action == ROUTE:
        dest = _base(_call(args.get('dest')))
        if chk.check_call(dest, ssid=False)[1] or dest == partner:
            return None, BAD_DEST
        region = str(args.get('region') or '').strip().upper()[:TEXT_MAX]
    return {'action': action, 'tab': TAB[action], 'partner': partner, 'dest': dest, 'region': region}, ''


def pause_form(form: dict) -> tuple:
    out = dict(form or {})
    changed = not bool(out.get('noConnect'))
    out['noConnect'] = True
    return out, changed


def _lines(text) -> list:
    """ the entries of a list field as the tab reads them (spaces, commas, semicolons, lines) """
    return [x for x in str(text or '').replace(',', ' ').replace(';', ' ').upper().split() if x]


def route_form(form: dict, dest: str) -> tuple:
    out = dict(form or {})
    dest = _base(_call(dest))
    known = _lines(out.get('pn_fwd_bbs_out', ''))
    blocked = _lines(out.get('pn_fwd_not_bbs_out', ''))
    changed = False
    if dest not in [_base(c) for c in known]:
        known.append(dest)
        changed = True
    rest = [c for c in blocked if _base(c) != dest]
    if rest != blocked:
        changed = True
    if not out.get('pn_fwd', True):
        changed = True
    out.update(pn_fwd_bbs_out='\n'.join(known), pn_fwd_not_bbs_out='\n'.join(rest), pn_fwd=True)
    return out, changed
