"""
R83-1 B6 (KOORDINATION>CORE-346): the text encoding of a running connection. A hand choice in the status bar
(chan.set_encoding, local and remote GUI) is kept on the connection (charset_manual) and is read before the
station's UserDB value - for the QSO window, sending, the link holder and the CLI - also without a UserDB entry,
and the automatic finding (GCV-55) never changes it. One reader for all of them: conn_encoding().
"""

ATTR = 'charset_manual'


def conn_encoding(conn, default: str = '') -> str:
    """ the hand choice of the connection, else the Encoding of its UserDB entry, else default """
    manual = getattr(conn, ATTR, '')
    if isinstance(manual, str) and manual:
        return manual
    ent = getattr(conn, 'user_db_ent', None)
    return str(getattr(ent, 'Encoding', '') or '') or default


def is_manual(conn) -> bool:
    manual = getattr(conn, ATTR, '')
    return isinstance(manual, str) and bool(manual)
