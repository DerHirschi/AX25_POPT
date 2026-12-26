"""
SMTP submission server of the BBS (doc/protokolle/bbs_smtp.md 2.1, 6, 9): the server of POP3 (pop3_server.Pop3Server:
the selector thread for accept, limits, reading, writing and the TLS handshake; the worker thread for the sessions)
with the SMTP connection and its answers. It never opens a connection of its own (spec 1). Tk-free.
"""
from bbs.mail_server import smtp_session as ss
from bbs.mail_server.pop3_conn import READ_AHEAD
from bbs.mail_server.pop3_server import Pop3Server
from bbs.mail_server.smtp_conn import LINE_MAX, SmtpConn
from cfg.logger_config import logger

SERVICE = 'smtp'


class SmtpServer(Pop3Server):
    CONN_CLS = SmtpConn
    NAME = 'SMTP'
    E_BUSY = ss.E_BUSY
    LOGGED_IN = ss.TRANSACTION
    TLS_WORD = 'STARTTLS'
    INBUF_MAX = LINE_MAX * READ_AHEAD

    def start(self):
        ok, reason = super().start()
        if ok and not int(self._cfg.get('day_bl', 0) or 0):
            # SECURITY>BBS-65 SOLL 6: 0 = unlimited is the user's choice (N176), said at every start
            logger.warning('SMTP: no day limit for bulletins (day_bl 0): a stolen mail password could send '
                           'bulletins without limit')
        return ok, reason
