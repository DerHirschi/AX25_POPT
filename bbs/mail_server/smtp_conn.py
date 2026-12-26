"""
One SMTP connection without a socket (doc/protokolle/bbs_smtp.md 2.1, 8): the connection of POP3
(pop3_conn.Pop3Conn: limits, the first-line check, the 1 s delay of AUTH, idle and session timeouts, STARTTLS
with the plain input before the handshake dropped - SECURITY>BBS-65 SOLL 3 -, revocation, shutdown) with the SMTP
session. Two differences: a line may have 998 bytes + CRLF (DATA; a command line is checked for 512 in the
session), and every line goes to the session WITH its end, so DATA tells CRLF.CRLF from a bare LF (SOLL 5).
Tk-free.
"""
from bbs.mail_server import smtp_session as ss
from bbs.mail_server.pop3_conn import Pop3Conn

LINE_MAX = 1000                 # bytes incl. CRLF (RFC 5321 4.5.3.1.6)


class SmtpConn(Pop3Conn):
    PROTO = ss
    NAME = 'SMTP'
    LINE_MAX = LINE_MAX
    E_TIMEOUT = ss.E_TIMEOUT

    def _split(self) -> bool:
        """ inbuf -> lines with their ends; False if the connection was closed """
        while not self.closed:
            pos = self.inbuf.find(b'\n')
            if self.skipping:
                if pos < 0:
                    self.inbuf = b''
                    return True
                self.inbuf = self.inbuf[pos + 1:]
                self.skipping = False
                continue
            if pos < 0:
                if len(self.inbuf) >= self.LINE_MAX:
                    self.inbuf = b''
                    self.skipping = True
                    if not self._long_line():
                        return False
                return True
            raw, self.inbuf = self.inbuf[:pos + 1], self.inbuf[pos + 1:]
            if len(raw) > self.LINE_MAX:
                if not self._long_line():
                    return False
                continue
            self.long_lines = 0
            if self.first:
                self.first = False
                if not self.ctx.sec.check_first(self.ip, raw):
                    self._close('foreign')
                    return False
            self.lines.append(raw)
        return False
