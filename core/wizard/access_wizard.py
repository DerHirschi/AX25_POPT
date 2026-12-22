"""
Wizard W5 'access and passwords' (DEV-Wizard, plan §5 W5). Tk-free.

Steps: call (the sysop's own call; passwords belong to the base call) -> PRP admin password (keep / new; rules of
prp/prp_password.py, at least 8 characters) -> sysop level (A2, audit Testwache 22.12.: the password alone gave
no SEC and no PRP admin after the login; the level 'admin' on the base call does, see UserDB/rights_manager N54)
-> Telnet access (keep / off / with password / call only; the
password stored as PBKDF2 hash, rules of telnet_auth) -> preview. Passwords are never shown in the preview and
never logged (Field secret).

PRP password and DEV-PRP O15 (N43 f, 'store the PRP password hashed'): until O15 the user DB keeps it in plain
text (decision Q10): the wizard says so. Both places are wrapped in the two functions below; when O15 is there,
only they change (board entry of DEV-Plan-Wizard):
    store_prp_password(rights, call, password) -> '' or error text
    prp_stored_hashed() -> bool
Today store_prp_password goes through rights_manager.set_prp_password(), the same function the console tool
'PoPT.py --set-password ... --for prp' (Headless S0c) uses: one function, two callers.

Sends nothing; no radio rule needed.
"""
from __future__ import annotations

import types

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Note, Step, Wizard,
                               KIND_CHOICE, KIND_INFO, KIND_PASSWORD, KIND_TEXT)

WIZARD_ID = 'access'
KEEP, NEW = 'keep', 'new'
ADMIN = 'admin'                 # UserDB/rights_manager.PRP_ADMIN_LEVEL: all commands and PRP admin after the login
TN_KEEP = 'keep'


# ------------------------------------------------------------ O15 swap point (DEV-PRP)
def store_prp_password(rights, call: str, password: str) -> str:
    """ Stores the PRP login password of call (base call). '' = ok, else an error text (English).
    O15: replace with the hashed store of DEV-PRP. """
    return rights.set_prp_password(call, password)


def prp_stored_hashed() -> bool:
    """ False until DEV-PRP O15 stores the PRP password hashed (then the plain text note goes). """
    return False
# ------------------------------------------------------------


def rights_manager(user_db):
    from UserDB.rights_manager import PRPRightsManager
    return PRPRightsManager(types.SimpleNamespace(userDB=user_db))


def base_call(call) -> str:
    return checks.clean_call(call).split('-')[0]


def sysop_call(stations: dict) -> str:
    users = sorted(checks.clean_call(c) for c, cfg in (stations or {}).items()
                   if str((cfg or {}).get('stat_parm_cli', '')).upper() == 'USER')
    return users[0].split('-')[0] if users else ''


def access_info(user_db, call: str) -> dict:
    """ dict(prp_set, tn_mode, tn_pw_set, level) of the base call, read only (no entry is created).
    level: the rights the sysop set on the base call - a level name, 'custom' (own rights) or '' (none: the
    default level counts). """
    from ax25.ax25_ports.telnet.telnet_auth import access_state
    from UserDB.rights_manager import _explicit_rights
    call = base_call(call)
    entry = user_db.get_entry(call, add_new=False) if (user_db is not None and call) else None
    tn = access_state(entry)
    rights = _explicit_rights(entry)
    return dict(prp_set=bool(getattr(entry, 'auth_password', None)) if entry is not None else False,
                tn_mode=tn['mode'], tn_pw_set=tn['pw_set'],
                level='custom' if isinstance(rights, dict) else (rights or ''))


def set_sysop_level(user_db, call: str) -> str:
    """ A2: the level 'admin' on the base call (own rights the sysop set are replaced). '' = ok, else an
    error key or text. Goes through rights_manager.set_rights_level (DEV-Rechte RECHTE>PLAN-WIZARD-1: security
    audit 'rights'/'level_set' with old and new value, held/volatile entries refused, one log line).
    Bridge until DEV-UserDB 2fcb6e75 is in the integration branch: without it the level is set here. """
    from UserDB import rights_manager as rm
    setter = getattr(rm, 'set_rights_level', None)
    if setter is not None:
        return setter(base_call(call), ADMIN, user_db, by='wizard')
    entry = user_db.get_entry(base_call(call), add_new=True)
    if entry is None:
        return 'rights_err_call'
    entry.rights = ADMIN
    user_db.save_data()
    return ''


def check_prp(state) -> list:
    from prp.prp_password import check_prp_password
    if state.get('prp') != NEW:
        return []
    pw = state.get('prp_pw') or ''
    if pw != (state.get('prp_pw2') or ''):
        return [('prp_pw2', 'tn_pw_mismatch', ())]
    error = check_prp_password(pw)
    return [('prp_pw', 'wz_err_ac_prp', (error,))] if error else []


def check_telnet(state, info) -> list:
    from ax25.ax25_ports.telnet.telnet_auth import check_password_rules
    if state.get('tn') != 'password':
        return []
    pw = state.get('tn_pw') or ''
    if not pw and info.get('tn_pw_set'):
        return []                               # mode password, the stored hash stays
    if pw != (state.get('tn_pw2') or ''):
        return [('tn_pw2', 'tn_pw_mismatch', ())]
    error = check_password_rules(pw)
    return [('tn_pw', error, ())] if error else []


def build(stations: dict = None, user_db=None) -> Wizard:
    """ stations: POPT_CFG.get_stat_CFGs(); user_db: the UserDB (USER_DB), read for the current state. """
    stations = dict(stations or {})

    def info(state):
        return access_info(user_db, state.get('call'))

    def prp_choices(state):
        have = info(state)['prp_set']
        return [Choice(KEEP, 'wz_ac_prp_keep' if have else 'wz_ac_prp_none', 'wz_ac_prp_keep_help' if have
                       else 'wz_ac_prp_none_help', icon='later'),
                Choice(NEW, 'wz_ac_prp_new', 'wz_ac_prp_new_help', icon='kernel')]

    def tn_choices(state):
        from ax25.ax25_ports.telnet.telnet_auth import TN_ACCESS_CALL, TN_ACCESS_OFF, TN_ACCESS_PASSWORD
        cur = info(state)['tn_mode']
        return [Choice(TN_KEEP, 'wz_ac_tn_keep', f'tn_mode_{cur}', icon='later'),
                Choice(TN_ACCESS_OFF, 'tn_mode_off', 'wz_ac_tn_off_help', icon='fail'),
                Choice(TN_ACCESS_PASSWORD, 'tn_mode_password', 'wz_ac_tn_pw_help', icon='telnet'),
                Choice(TN_ACCESS_CALL, 'tn_mode_call', 'wz_ac_tn_call_help', icon='warn')]

    def level_choices(state):
        cur = info(state)['level']
        if cur == ADMIN:
            keep_help = 'wz_ac_lv_is_admin'
        elif cur == 'custom':
            keep_help = 'wz_ac_lv_custom_help'
        else:
            keep_help = 'wz_ac_lv_low_help'
        return [Choice(ADMIN, 'wz_ac_lv_admin', 'wz_ac_lv_admin_help', icon='kernel'),
                Choice(KEEP, 'wz_ac_lv_keep', keep_help, icon='later')]

    def level_default(state):
        return KEEP if info(state)['level'] in (ADMIN, 'custom') else ADMIN

    def call_check(state):
        return [] if base_call(state.get('call')) else [('call', 'wz_err_required', ())]

    steps = [
        Step('call', 'wz_ac_call_title', help_key='wz_ac_call_help', image='kernel', icon='station',
             check=call_check, fields=[
                 Field('call', KIND_TEXT, 'wz_ac_call', help_key='wz_ac_call_hint', required=True,
                       check=checks.check_call, default=sysop_call(stations), width=12),
             ]),
        Step('prp', 'wz_ac_prp_title', help_key='wz_ac_prp_help', icon='kernel', check=check_prp, fields=[
            Field('prp', KIND_CHOICE, 'wz_ac_prp', choices=prp_choices, default=KEEP),
            Field('prp_pw', KIND_PASSWORD, 'wz_ac_pw', help_key='wz_ac_prp_rules', required=True, width=24,
                  visible=lambda s: s.get('prp') == NEW),
            Field('prp_pw2', KIND_PASSWORD, 'wz_ac_pw2', required=True, width=24,
                  visible=lambda s: s.get('prp') == NEW),
            Field('prp_plain', KIND_INFO, 'wz_ac_prp_plain',
                  visible=lambda s: s.get('prp') == NEW and not prp_stored_hashed()),
        ]),
        Step('level', 'wz_ac_lv_title', help_key='wz_ac_lv_help', icon='kernel', fields=[
            Field('level', KIND_CHOICE, 'wz_ac_lv', choices=level_choices, default=level_default),
        ]),
        Step('telnet', 'wz_ac_tn_title', help_key='wz_ac_tn_help', icon='telnet',
             check=lambda s: check_telnet(s, info(s)), fields=[
                 Field('tn', KIND_CHOICE, 'wz_ac_tn', choices=tn_choices, default=TN_KEEP),
                 Field('tn_pw', KIND_PASSWORD, 'wz_ac_pw', help_key='wz_ac_tn_rules', width=24,
                       visible=lambda s: s.get('tn') == 'password'),
                 Field('tn_pw2', KIND_PASSWORD, 'wz_ac_pw2', width=24,
                       visible=lambda s: s.get('tn') == 'password'),
                 Field('tn_info', KIND_INFO, 'wz_ac_tn_info',
                       visible=lambda s: s.get('tn') == 'password' and info(s)['tn_pw_set']),
             ]),
    ]

    def _plan(state):
        return plan(state, info(state))

    def _notes(state):
        return notes(state, info(state))

    wizard = Wizard(WIZARD_ID, 'wz_ac_title', steps, _plan, apply, icon='kernel', notes=_notes)
    wizard.user_db = user_db
    return wizard


def plan(state: dict, info: dict) -> list:
    call = base_call(state.get('call'))
    out = [Change('access', 'wz_ch_ac_call', new=call)]
    if state.get('prp') == NEW:
        out.append(Change('access', 'wz_ch_ac_prp', new='x', old='x' if info.get('prp_set') else '', secret=True))
    if sets_level(state, info):
        out.append(Change('access', 'wz_ch_ac_lv', new=ADMIN, old=info.get('level') or '-'))
    tn = state.get('tn')
    if tn and tn != TN_KEEP:
        out.append(Change('access', f'wz_ch_ac_tn_{tn}', new='✔'))
        if tn == 'password' and state.get('tn_pw'):
            out.append(Change('access', 'wz_ch_ac_tn_pw', new='x', old='x' if info.get('tn_pw_set') else '',
                              secret=True))
    return out


def sets_level(state: dict, info: dict) -> bool:
    return state.get('level') == ADMIN and info.get('level') != ADMIN


def notes(state: dict, info: dict) -> list:
    ret = []
    if state.get('level') == ADMIN and state.get('prp') != NEW and not info.get('prp_set'):
        ret.append(Note('wz_note_ac_lv_nopw', icon='warn'))     # admin works only after a login
    if sets_level(state, info) and info.get('level') == 'custom':
        ret.append(Note('wz_note_ac_lv_custom', icon='warn'))
    if state.get('prp') == NEW and not prp_stored_hashed():
        ret.append(Note('wz_note_ac_prp_plain', icon='warn'))
    if state.get('tn') == 'call':
        ret.append(Note('wz_note_ac_tn_call', icon='warn'))
    if state.get('tn') == 'password':
        ret.append(Note('tn_pw_plain_hint', icon='info'))
    if state.get('prp') != NEW and not sets_level(state, info) and state.get('tn') in (None, '', TN_KEEP):
        ret.append(Note('wz_note_ac_nothing', icon='info'))
    return ret


def apply(state: dict, ctx=None) -> list:
    """ ctx: dict with user_db (default USER_DB), rights (a rights manager, default one on user_db). """
    ctx = ctx or {}
    user_db = ctx.get('user_db')
    if user_db is None:
        from UserDB.UserDBmain import USER_DB as user_db
    call = base_call(state.get('call'))
    if not checks.is_valid_call(call):
        return [ApplyResult(False, 'wz_err_call', (call,))]
    if getattr(user_db, '_save_blocked', False):
        return [ApplyResult(False, 'wz_res_ac_db_blocked')]
    rights = ctx.get('rights') or rights_manager(user_db)
    results = []
    if state.get('prp') == NEW:
        error = store_prp_password(rights, call, state.get('prp_pw') or '')
        if error:
            return results + [ApplyResult(False, 'wz_res_ac_prp_fail', (error,))]
        results.append(ApplyResult(True, 'wz_res_ac_prp_hashed' if prp_stored_hashed() else 'wz_res_ac_prp', (call,)))
    if sets_level(state, access_info(user_db, call)):
        error = set_sysop_level(user_db, call)
        if error:
            from fnc.str_fnc import get_strTab
            text = get_strTab(error, ctx.get('lang', 0), warning=False)
            return results + [ApplyResult(False, 'wz_res_ac_lv_fail', (text,))]
        results.append(ApplyResult(True, 'wz_res_ac_lv', (call,)))
    tn = state.get('tn')
    if tn and tn != TN_KEEP:
        password = (state.get('tn_pw') or None) if tn == 'password' else None
        error = rights.set_telnet_access(call, tn, password)
        if error:
            from fnc.str_fnc import get_strTab
            text = get_strTab(error, ctx.get('lang', 0), warning=False)
            return results + [ApplyResult(False, 'wz_res_ac_tn_fail', (text,))]
        results.append(ApplyResult(True, f'wz_res_ac_tn_{tn}', (call,)))
    if not results:
        results.append(ApplyResult(True, 'wz_res_ac_nothing'))
    return results
