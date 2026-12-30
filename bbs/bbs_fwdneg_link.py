""" PRIO 58e FWDNEG side A on an outgoing connection (doc/protokolle/bbs_fwdneg.md 3.1).

Sits in ax25_conn.bbs_connection like a forward session, so the connection hands it the received data
(connection_rx), the cron (connection_cron) and the disconnect (end_conn). It waits for the greeting of B:
only with the PoPT SID '[PoPTBOX-...$]' does FWDNEG start, otherwise A disconnects without sending anything.
No Tk; the draft goes to the BBS (fwdneg_draft), nothing is stored as partner.
"""
import time

from bbs import bbs_fwdneg as fn

GREETING_WAIT_S = 90            # connect + C-text of B; then without a PoPT SID: disconnect
GREETING_MAX    = 4096          # bytes of greeting kept for the SID check


class FwdNegLink:

    def __init__(self, bbs, ax25_conn, neg: fn.NegA, log=None, now: float = None):
        self._bbs = bbs
        self._conn = ax25_conn
        self.neg = neg
        self._log = log
        self._greeting = b''
        self._buf = b''
        self._since = time.time() if now is None else now
        self._ended = False
        self._drafted = False
        neg.watch_l2(ax25_conn)             # R75: the step time from the L2 ack of our lines on

    # ------------------------------------------------------------------ hooks of the connection
    def connection_rx(self, raw_data) -> bool:
        now = time.time()
        data = bytes(raw_data or b'')
        if self._ended or not data:
            return True
        if self.neg.state == fn.S_CONNECT:
            self._greeting = (self._greeting + data)[-GREETING_MAX:]
            out = self.neg.greeting(self._greeting.decode('ASCII', 'replace'), now)
            self._send(out)
            return True
        self._buf += data
        if len(self._buf) > 4 * fn.LINE_MAX * fn.BLOCK_MAX:
            self._buf = b''
            self._send(self.neg.feed('\x00', now))
            return True
        parts = self._buf.replace(b'\r\n', b'\r').replace(b'\n', b'\r').split(b'\r')
        self._buf = parts.pop()
        out = []
        for line in parts:
            if not line or self.neg.done:
                continue
            try:
                text = line.decode('ASCII')
            except UnicodeDecodeError:
                text = '\x00'
            out += self.neg.feed(text, now)
        self._send(out)
        return True

    def connection_cron(self):
        if self._ended:
            return
        now = time.time()
        if self.neg.state == fn.S_CONNECT:
            if now - self._since > GREETING_WAIT_S:
                self._send(self.neg.no_sid())
            return
        self.neg.l2_check(self._conn, now)
        self._send(self.neg.tick(now))

    def end_conn(self):
        """ the connection went away (or we end it) """
        if self._ended:
            return
        self._ended = True
        if not self.neg.done:
            self.neg._log('connection lost')        # P120: also in the step log
        self._flush_log()
        self._end(lost=True)
        release = getattr(self._bbs, '_fwdneg_a_release', None)
        if callable(release):
            release(self.neg.peer)

    # ------------------------------------------------------------------ helpers
    def _send(self, lines):
        if lines:
            self._conn.send_data(('\r'.join(lines) + '\r').encode('ASCII'))
        self._flush_log()
        if not self.neg.done:
            return
        if self.neg.draft is not None and not self._drafted:
            self._drafted = True
            self._bbs.fwdneg_draft(self.neg.draft)
        self._end()
        if self.neg.disconnect and not self._ended:
            self.end_conn()
            self._conn.conn_disco()

    def _end(self, lost: bool = False):
        """ PRIO 127 a F2: the result to the BBS once (fwdneg_end keeps one result per run) """
        end = getattr(self._bbs, 'fwdneg_end', None)
        if callable(end):
            end(self.neg, 'A', lost=lost)

    def _flush_log(self):
        for text in self.neg.log_lines:
            if self._log is not None:
                self._log(f'FWDNEG {self.neg.peer}: {text}')
        self.neg.log_lines.clear()
