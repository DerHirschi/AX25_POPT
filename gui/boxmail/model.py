""" Box mail list, Tk-free part of the side tab: what the table shows and what the buttons may do. """
import os

from cfg.cfg_fnc import is_safe_call_dirname
from cfg.constant import CFG_data_path, CFG_usertxt_path
from core.boxmail.box_const import box_key   # constants only (S2, R62)

SYM_STORED = '✓'      # complete local copy
SYM_PART = '…'        # incomplete local copy
SYM_NONE = ''


def known_boxes(base: str = '') -> list:
    """ [(own, box)] of every stored list, own calls from data/userdata/<CALL>/boxmail """
    base = base or os.path.join(CFG_data_path, CFG_usertxt_path)
    out = []
    try:
        owns = sorted(os.listdir(base))
    except OSError:
        return out
    for own in owns:
        root = os.path.join(base, own, 'boxmail')
        if not is_safe_call_dirname(own) or not os.path.isdir(root):
            continue
        for box in sorted(os.listdir(root)):
            if is_safe_call_dirname(box) and os.path.isfile(os.path.join(root, box, 'index.json')):
                out.append((own, box))
    return out


def box_label(own: str, box: str) -> str:
    return f"{box}  ({own})"


def row_box(row) -> tuple:
    """ (own, box) of a channel row (query 'channels' / 'channel'), ('', '') without one """
    if not row:
        return '', ''
    return box_key(row.get('my_call', '')), box_key(row.get('to_call', ''))


def send_encoding(name) -> str:
    """ the station's encoding (UserDB) for the read command; UTF-8 when empty or unknown, as before """
    import codecs
    name = str(name or '') or 'UTF-8'
    try:
        codecs.lookup(name)
    except LookupError:
        return 'UTF-8'
    return name


def conn_box(conn) -> tuple:
    """ (own, box) of a connection, ('', '') without one """
    if conn is None:
        return '', ''
    return box_key(getattr(conn, 'my_call_str', '')), box_key(getattr(conn, 'to_call_str', ''))


def table_rows(rows: dict, only_local=False, only_new=False) -> list:
    """ [(nr, values)] newest first; values = (nr, flag+symbol, from, title) """
    out = []
    for nr in sorted(rows, reverse=True):
        r = rows[nr]
        stored = bool(r.get('stored'))
        if only_local and not stored:
            continue
        if only_new and 'N' not in str(r.get('flag', '')):
            continue
        sym = (SYM_STORED if r.get('complete') else SYM_PART) if stored else SYM_NONE
        title = r.get('title', '') or r.get('raw', '')        # unknown box: the line as sent
        out.append((nr, (nr, f"{r.get('flag', '')} {sym}".strip(), r.get('frm', ''), title)))
    return out


def row_tip(row: dict, tr) -> str:
    if not row:
        return ''
    return '\n'.join((
        f"{tr('bxm_to')}: {row.get('to', '')}@{row.get('at', '')}",
        f"{tr('bxm_from')}: {row.get('frm', '')}",
        f"{tr('bxm_date')}: {row.get('date', '')}   {tr('bxm_size')}: {row.get('size', '')}",
        row.get('title', ''),
    ) + ((row['raw'],) if row.get('raw') else ()))


def can_read(sel_nr, view_box: tuple, conn_box_now: tuple) -> str:
    """ '' if 'R n' may be sent now, else the key of the reason (shown as tooltip) """
    if sel_nr is None:
        return 'bxm_why_select'
    if not conn_box_now[1]:
        return 'bxm_why_no_conn'
    if conn_box_now != tuple(view_box):
        return 'bxm_why_other_box'
    return ''


def read_command(nr: int) -> str:
    return f"R {int(nr)}\r"
