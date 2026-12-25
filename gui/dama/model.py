"""
DAMA diagnosis model: moved to ax25/ax25_ports/dama_diag.py (R40) so that the node CLI can use it without the GUI.
This name stays for the window, the MH list and the tests. Below: the GUI-only parts (PRIO 46 rest, R42).
"""
# GUI-194 (R62): the pure helpers by name (texts, rows, labels of given snapshots); port_snapshots and
# _snapshot_failed ask live port objects and stay in the core (the window reads the facade query dama.ports)
from ax25.ax25_ports.dama_diag import (  # noqa: F401  (re-exported, old names)
    MARK_OUR_MASTER, MARK_OUR_USER, SLAVE_REASONS, USER_STATES, _text, diag_ports, event_rows, master_head,
    master_rows, mh_dama_label, mh_masters_by_port, norm_call, own_dama, port_label, port_summary, reason_text,
    secs, slave_head, slave_rows, state_text)

# inner tab of the port settings with the DAMA fields (gui/settings/port_settings/tab.py, protocol_model)
PORT_SETTINGS_PAGE = 't2e_grp_protocol'


def mh_row_port(values: dict):
    """ port id of an MH row: column 'mh_port' is '<id> <name>' (guiMH._format_tree_ent); None if not a number """
    text = str((values or {}).get('mh_port', '') or '').strip()
    first = text.split()[0] if text else ''
    try:
        return int(first)
    except ValueError:
        return None


def mh_row_has_dama(values: dict) -> bool:
    """ the row shows a DAMA mark in 'EAX/DAMA' (DAMA-M, DAMA-M●, DAMA-S, DAMA-S?) and has a port """
    marks = str((values or {}).get('mh_proto', '') or '').split()
    return any(mark.startswith('DAMA') for mark in marks) and mh_row_port(values) is not None


def column_width(width: int, text: str, measure, pad: int = 16) -> int:
    """ table column at least as wide as its heading text (other languages, wider fonts) """
    try:
        need = int(measure(str(text))) + pad
    except Exception:      # noqa: BLE001 - font gone (window closing): keep the designed width
        need = 0
    return max(int(width), need)
