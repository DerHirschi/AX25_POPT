"""Address book of the message center (PRIO 86 E7, owner DEV-UserDB): its constants and pure text helpers.

Pure at import (R62b KOORDINATION>USERDB-80): the GUI may import this module directly (split_address for the
status line); everything that reads or writes the User-DB goes through the facade addressbook.* (addressbook_ui_port).
UserDB.addressbook re-exports every name (same objects).
"""
from fnc.ax25_fnc import call_tuple_fm_call_str
from UserDB.userdb_fields import CALL_MAX, FIELD_MAX

ROW_KEYS = ('call', 'name', 'route', 'prmail', 'note', 'fav', 'in_book')
SUGGEST_MAX = 50
SYSOP_SRC = 'M'             # userdb_meta.RANKS: the sysop's own value wins over learned ones
# facade limits (addressbook_ui_port)
LIST_MAX = 500              # rows of addressbook.list
QUERY_MAX = CALL_MAX        # call prefix or part of a name
NAME_MAX = ROUTE_MAX = NOTE_MAX = FIELD_MAX
FROM_MAX = CALL_MAX + 1 + FIELD_MAX     # 'CALL@ROUTE'


def base_call(call) -> str:
    """ the base call (no SSID), upper case; '' for an empty or invalid call """
    text = str(call or '').strip().upper()
    return call_tuple_fm_call_str(text)[0] if text else ''


def split_address(address) -> tuple:
    """ 'MD1ABC@MD2BBS.#XX.DEU.EU' -> ('MD1ABC', 'MD2BBS.#XX.DEU.EU'); 'MD1ABC' -> ('MD1ABC', '') """
    text = str(address or '').strip().upper().replace(' ', '')
    call, _, route = text.partition('@')
    return call, route
