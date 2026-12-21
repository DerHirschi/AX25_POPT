""" Passive observer of QSO text (no Tk, no thread of its own).

The GUI feeds every decoded RX text and the TX echo of a connection (in the Tk thread, from the QSO spooler):
  - a list block starts at a format's rule line and ends at the first blank or foreign line; its rows go into the
    store of (own call, box call);
  - 'R n' in the TX echo (typed by the user or sent by a double click) starts collecting the answer until the
    format's end marker, the next command, MAX_READ_BYTES or READ_TIMEOUT; then the mail is stored (complete or not).
Nothing is ever sent from here. """
import re
import time

from cfg.logger_config import logger
from core.boxmail.formats import FORMATS
from core.boxmail.store import MAX_MSG_BYTES

MIN_INCOMPLETE_LINES = 3     # an unfinished answer shorter than this (e.g. 'not found') is not kept
READ_TIMEOUT = 180.0          # s, an 'R n' answer that takes longer is stored as incomplete
END_SETTLE = 3.0              # s after the end marker: a later marker with the same number wins (quoted mail)
MAX_LIST_ROWS = 2000          # rows of one list block
_READ_CMD = re.compile(r'^\s*[Rr]\s+(\d{1,9})\s*$')


def box_key(call: str) -> str:
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


class _Chan:
    __slots__ = ('own', 'box', 'rest', 'fmt', 'rows', 'read_nr', 'read_lines', 'read_bytes', 'read_t0',
                 'read_end_at', 'read_end_t')

    def __init__(self, own, box):
        self.own, self.box = own, box
        self.rest = ''
        self.fmt = None
        self.rows = None
        self.read_nr = None
        self.read_lines = []
        self.read_bytes = 0
        self.read_t0 = 0.0
        self.read_end_at = None     # number of text lines before the last end marker seen
        self.read_end_t = 0.0


class BoxMailObserver:
    def __init__(self, store_for, enabled=lambda: True, clock=time.monotonic):
        """ store_for(own_call) -> BoxMailStore or None; enabled() -> bool (the settings switch) """
        self._store_for = store_for
        self._enabled = enabled
        self._clock = clock
        self._chans = {}
        self.changes = 0            # bumped on every stored list or mail: the GUI refreshes when it changed
        self.last_box = ('', '')    # (own, box) of the last change

    # ------------------------------------------------------------------ feeding
    def _chan(self, key, own, box) -> _Chan:
        ch = self._chans.get(key)
        own, box = box_key(own), box_key(box)
        if ch is None or (ch.own, ch.box) != (own, box):
            if ch is not None:
                self._finish(ch)
            ch = _Chan(own, box)
            self._chans[key] = ch
        return ch

    def feed_rx(self, key, own: str, box: str, text: str):
        if not text or not self._enabled():
            return
        ch = self._chan(key, own, box)
        data = ch.rest + str(text).replace('\r\n', '\r').replace('\n', '\r')
        lines = data.split('\r')
        ch.rest = lines.pop()
        for line in lines:
            self._line(ch, line)
        self._check_read_timeout(ch)

    def feed_tx(self, key, own: str, box: str, text: str):
        if not text or not self._enabled():
            return
        ch = self._chan(key, own, box)
        for line in str(text).replace('\r\n', '\r').replace('\n', '\r').split('\r'):
            if not line.strip():
                continue
            m = _READ_CMD.match(line)
            self._close_list(ch)
            if ch.read_nr is not None:
                self._finish_read(ch, complete=False)
            if m:
                ch.read_nr = int(m.group(1))
                ch.read_lines, ch.read_bytes, ch.read_t0 = [], 0, self._clock()
                ch.read_end_at = None

    def close(self, key):
        """ the connection is gone: keep what was seen """
        ch = self._chans.pop(key, None)
        if ch is not None:
            if ch.rest:
                self._line(ch, ch.rest)
                ch.rest = ''
            self._finish(ch)

    def tick(self):
        for ch in list(self._chans.values()):
            self._check_read_timeout(ch)

    # ------------------------------------------------------------------ parsing
    def _line(self, ch: _Chan, line: str):
        if ch.read_nr is not None:
            for fmt in FORMATS.values():
                if fmt.read_end(line) == ch.read_nr:
                    # the last marker with this number counts: a quoted mail may carry one (DEV-BBS hint)
                    ch.read_end_at, ch.read_end_t = len(ch.read_lines), self._clock()
                    ch.read_lines.append(line)
                    return
            ch.read_lines.append(line)
            ch.read_bytes += len(line) + 1
            if ch.read_bytes >= MAX_MSG_BYTES:
                self._finish_read(ch, complete=False)
            return
        if ch.rows is not None:
            row = ch.fmt.parse_row(line)
            if row is not None:
                if len(ch.rows) < MAX_LIST_ROWS:
                    ch.rows.append(row)
                return
            self._close_list(ch)
        for fmt in FORMATS.values():
            if fmt.is_rule(line):
                ch.fmt, ch.rows = fmt, []
                return

    def _close_list(self, ch: _Chan):
        rows, ch.rows = ch.rows, None
        if rows:
            store = self._store_for(ch.own)
            if store is None:
                return
            try:
                store.merge_rows(ch.box, rows)
            except OSError as ex:
                logger.warning(f"Box mail: list of {ch.box} not stored: {ex}")
                return
            self._changed(ch)

    def _check_read_timeout(self, ch: _Chan):
        if ch.read_nr is None:
            return
        now = self._clock()
        if ch.read_end_at is not None and now - ch.read_end_t > END_SETTLE:
            self._finish_read(ch, complete=True)
        elif now - ch.read_t0 > READ_TIMEOUT:
            self._finish_read(ch, complete=False)

    def _finish_read(self, ch: _Chan, complete: bool):
        """ with an end marker seen, the text up to the last one is complete, whatever ends the reading """
        nr, lines = ch.read_nr, ch.read_lines
        if ch.read_end_at is not None:
            lines, complete = lines[:ch.read_end_at], True
        ch.read_nr, ch.read_lines, ch.read_bytes, ch.read_end_at = None, [], 0, None
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if nr is None or not lines:
            return
        if not complete and sum(1 for ln in lines if ln.strip()) < MIN_INCOMPLETE_LINES:
            return
        store = self._store_for(ch.own)
        try:
            saved = store is not None and store.save_msg(ch.box, nr, '\n'.join(lines) + '\n', complete)
        except OSError as ex:
            logger.warning(f"Box mail: mail {nr} of {ch.box} not stored: {ex}")
            return
        if saved:
            self._changed(ch)

    def _finish(self, ch: _Chan):
        self._close_list(ch)
        if ch.read_nr is not None:
            self._finish_read(ch, complete=False)

    def _changed(self, ch: _Chan):
        self.changes += 1
        self.last_box = (ch.own, ch.box)
