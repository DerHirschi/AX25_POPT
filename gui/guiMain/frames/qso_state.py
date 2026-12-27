"""
The QSO state field of the status bar (guiMain_ConnStatusFrame): seven places, one letter each, '-' when off or
not known (KOORDINATION R72, user wish: C and P on places 4 and 5).

  S  sysop rights of the connection (Priv)          L  link holder on          R  RNR (receive not ready)
  C  compression in use on the link (on, or one direction - not only set up)
  P  PRP handshake with the remote station done
The row is the query channel_detail (the state row of core/ui_port/chan_port.state_row) - a frozen copy in the
remote GUI: only get() is used. Tk-free.
"""

WIDTH = 7
COMP_ACTIVE = ('on', 'tx', 'rx')        # CompLink.state(): ask / err / off compress nothing


def _comp_active(row) -> bool:
    comp = row.get('comp')
    try:
        return comp is not None and comp.get('state') in COMP_ACTIVE
    except AttributeError:
        return False                    # not a mapping: not known


def qso_state_text(row) -> str:
    """ 'SLRCP--' for the row of one connection; a missing field is '-' """
    if row is None:
        return '-' * WIDTH
    marks = (('S', row.get('sysop_priv') is True), ('L', row.get('link_holder') is True),
             ('R', row.get('rnr') is True), ('C', _comp_active(row)), ('P', row.get('prp_handshake') is True))
    text = ''.join(letter if on else '-' for letter, on in marks)
    return text.ljust(WIDTH, '-')
