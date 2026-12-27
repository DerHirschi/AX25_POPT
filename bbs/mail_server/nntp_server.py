"""
NNTP server of the BBS (doc/protokolle/bbs_nntp.md 2.1, 5, 6): the server of POP3 (pop3_server.Pop3Server: the
selector thread for accept, limits, reading, writing and the TLS handshake; the worker thread for the sessions)
with the NNTP connection and its answers. Tk-free.
"""
from bbs.mail_server import nntp_session as ns
from bbs.mail_server.nntp_conn import POST_LINE_MAX, NntpConn
from bbs.mail_server.pop3_conn import READ_AHEAD
from bbs.mail_server.pop3_server import Pop3Server

SERVICE = 'nntp'


class NntpServer(Pop3Server):
    CONN_CLS = NntpConn
    NAME = 'NNTP'
    E_BUSY = ns.E_BUSY
    LOGGED_IN = ns.TRANSACTION
    TLS_WORD = 'STARTTLS'
    INBUF_MAX = POST_LINE_MAX * READ_AHEAD          # a POST reads article lines of 1000 bytes (R70)
