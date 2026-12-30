"""
R73 L1 (SKIZZE_L1_FS_PRIVAT_GUI of DEV-FileTransfer): the private files in the FT manager's tab "File area" - the
switch quarantine / private over the one list, "→ Release as private ..." (ft.private_release) and deleting a
private file (ft.private_discard), the list of ft.private. Tk-free: the window formats what these return.

    VIEWS                         ('quar', 'priv') of the switch
    rows_of(entries, get)         {iid 'CALL/name': (call, name, size text, time text)} of ft.uploads / ft.private
    split_iid(iid)                (call, name) of a row
    buttons(view, selected, private_enabled) -> {'release': bool, 'delete': bool}
    ssid_base(target)             the base call when the target has an SSID ('' without one)
    reason(text, get)             a refusal of the private commands in the GUI language (else ft_view.reason_text)
"""
import time

from gui.ft import ft_view
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

VIEWS = ('quar', 'priv')

# the reasons of ft.private_release / ft.private_discard (ax25/ax25_ft/ft_ui_port.py, share_private, share_upload)
REASON_KEYS = {
    'private files are not enabled': 'ft_rsn_priv_off',
    'bad target call': 'ft_rsn_bad_target',
    'call: a station call': 'ft_rsn_bad_target',
    'name taken': 'ft_rsn_name_taken',
    'no such file': 'ft_rsn_no_file',
    'no private folder': 'ft_rsn_no_priv_dir',
}


def rows_of(entries, get) -> dict:
    rows = {}
    for e in entries or ():
        try:
            call, name = str(e['call']), str(e['name'])
        except (KeyError, TypeError):
            continue
        when = date_fmt.strftime('%d.%m. %H:%M', time.localtime(e['mtime'])) if e.get('mtime') else ''
        rows[f'{call}/{name}'] = (call, name, ft_view.fmt_size(int(e.get('size') or 0), get), when)
    return rows


def split_iid(iid) -> tuple:
    call, _sep, name = str(iid or '').partition('/')
    return call, name


def buttons(view: str, selected: bool, private_enabled: bool) -> dict:
    """ release: a quarantine upload chosen and private files on; delete: something chosen (both views) """
    return {'release': view == 'quar' and selected and private_enabled, 'delete': bool(selected)}


def ssid_base(target) -> str:
    text = str(target or '').strip().upper()
    base, sep, ssid = text.partition('-')
    return base if sep and base and ssid else ''


def reason(text, get) -> str:
    key = REASON_KEYS.get(str(text or '').strip().lower())
    if key is None and ':' in str(text or ''):      # 'target: call: a station call' of the facade's argument check
        key = REASON_KEYS.get(str(text).split(':', 1)[1].strip().lower())
    return get(key) if key else ft_view.reason_text(text, get)
