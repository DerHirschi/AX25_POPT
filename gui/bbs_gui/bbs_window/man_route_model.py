"""
B39 (bbs_forward.md 3.27, KOORDINATION>PLAN-AUTOMATION-57 E3): the fixed routes "mail to T always over partner P",
Tk-free part of the dialog man_route_dlg.ManRouteDialog. The facades (bbs/bbs_ui_port_settings.py, admin, local
only - a net admin reaches them, N172):

    bbs.man_routes                          -> [{kind 'call'|'bbs', value, partner, alt_path}]
    bbs.man_route_set(kind, value, partner) -> {ok, errors, moved_from}     (a value has one partner: set moves it)
    bbs.man_route_del(kind, value)          -> {ok, errors, removed_from}

The core checks everything again (bbs_man_route._norm, bbs_cfg_check); here only what the form can say at once.
Texts over tr(key) (get_strTab); nothing here asks the core.
"""
from collections.abc import Mapping

KINDS = ('call', 'bbs')
VALUE_MAX = 12                  # bbs_ui_port_settings.CALL_MAX: longer is a ValueError of the facade


def kind_text(kind, tr) -> str:
    return tr(f'mr_kind_{kind}') if kind in KINDS else str(kind or '')


def kind_choices(tr) -> list:
    return [(k, kind_text(k, tr)) for k in KINDS]


def norm_value(kind: str, value) -> str:
    """ as the core stores it: upper case, the SSID cut, for a box without its hierarchy (MD7BBX.#AB.DEU) """
    value = str(value or '').strip().upper()
    if kind == 'bbs':
        value = value.split('.')[0]
    return value.split('-')[0]


def check(kind: str, value, partner, partners=()) -> str:
    """ the text key of the first input error, '' if the form may go to the core """
    if kind not in KINDS:
        return 'mr_err_kind'
    value = norm_value(kind, value)
    if not value:
        return 'mr_err_value'
    if len(value) > VALUE_MAX or not value.isalnum():
        return 'mr_err_value_bad'
    partner = str(partner or '').strip().upper()
    if not partner:
        return 'mr_err_partner'
    if partners and partner not in partners:
        return 'mr_err_partner_unknown'
    return ''


def rows(value, tr) -> list:
    """ [(iid, (kind text, value, partner, note), tags)] of bbs.man_routes; iid 'kind:value'. A partner with
        alt_path ignores its call / BBS rules (bbs_forward.md 3.27): the note says so, never colour alone """
    out = []
    for r in value if isinstance(value, (list, tuple)) else ():
        if not isinstance(r, Mapping) or r.get('kind') not in KINDS:
            continue
        val = str(r.get('value') or '').upper()
        part = str(r.get('partner') or '').upper()
        alt = bool(r.get('alt_path'))
        out.append((f"{r['kind']}:{val}:{part}", (kind_text(r['kind'], tr), val, part,
                                                  tr('mr_note_alt_path') if alt else ''),
                    ('wait',) if alt else ()))
    return out


def split_iid(iid: str) -> tuple:
    """ (kind, value, partner) of a row id """
    parts = (str(iid or '').split(':') + ['', '', ''])[:3]
    return parts[0], parts[1], parts[2]


def result_text(action: str, value: str, partner: str, result, tr, error_lines=None) -> tuple:
    """ (ok, text) of the answer of bbs.man_route_set / _del; error_lines(errors) -> [str] (bbs_settings_save) """
    result = result if isinstance(result, Mapping) else {}
    errors = list(result.get('errors') or ())
    if not result.get('ok') or errors:
        lines = error_lines(errors) if (errors and error_lines) else [str(e) for e in errors]
        return False, tr('mr_not_saved') + ('\n' + '\n'.join(lines) if lines else '')
    if action == 'set':
        moved = [str(c).upper() for c in result.get('moved_from') or ()]
        text = tr('mr_set_done').format(value, partner)
        if moved:
            text += ' ' + tr('mr_moved_from').format(', '.join(moved))
        return True, text
    removed = [str(c).upper() for c in result.get('removed_from') or ()]
    if not removed:
        return True, tr('mr_del_none').format(value)
    return True, tr('mr_del_done').format(value, ', '.join(removed))
