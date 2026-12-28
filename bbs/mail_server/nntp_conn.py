"""
One NNTP connection without a socket (doc/protokolle/bbs_nntp.md 2.2, 4, 5): the connection of POP3
(pop3_conn.Pop3Conn: lines and their limits, the first-line check, pipelining in order, the 1 s delay of
AUTHINFO PASS, idle and session timeouts, STARTTLS, revocation, shutdown) with the NNTP session and a line of
512 bytes - 1000 while the article of a POST is read (R70; the session says which). Tk-free.

    conn = NntpConn(ctx, ip, port, send=..., close=..., start_tls=..., call_later=..., clock=...)
"""
from bbs.mail_server import nntp_session as ns
from bbs.mail_server.pop3_conn import (AUTH_MAX, LONG_LINES_MAX, READ_AHEAD, RECHECK_EVERY, SESSION_MAX,  # noqa: F401
                                       TLS_WAIT_MAX, Pop3Conn)

LINE_MAX = 512                  # bytes incl. CRLF of a command (RFC 3977 3.1, spec 2.2)
POST_LINE_MAX = ns.POST_LINE_MAX


class NntpConn(Pop3Conn):
    PROTO = ns
    NAME = 'NNTP'
    E_TIMEOUT = ns.E_TIMEOUT
    E_TOO_LONG = ns.E_TOO_LONG

    @property
    def LINE_MAX(self) -> int:     # noqa: N802 - the class attribute of Pop3Conn, per line here
        return self.session.line_max
