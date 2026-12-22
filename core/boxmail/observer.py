""" Passive observer of QSO text (no Tk, no thread of its own).

The GUI feeds every decoded RX text and the TX echo of a connection (in the Tk thread, from the QSO spooler):
  - a list block starts at a format's rule line and ends at the first blank or foreign line; its rows go into the
    store of (own call, box call);
  - without a rule line (unknown box) a tolerant parser takes a block of LOOSE_MIN_BLOCK or more clear list lines;
    shorter or unclear blocks are dropped, nothing is guessed (user, 22.12.);
  - 'R n' in the TX echo (typed by the user or sent by a double click) starts collecting the answer until the
    format's end marker (or else the box prompt), the next command, MAX_READ_BYTES or READ_TIMEOUT; then the mail
    is stored (complete or not).
Nothing is ever sent from here. """
import re
import time

from cfg.logger_config import logger
from core.boxmail.formats import FORMATS, is_prompt, loose_block_ok, parse_loose
from core.boxmail.store import MAX_MSG_BYTES

MIN_INCOMPLETE_LINES = 3     # an answer without end marker shorter than this ('not found' ...) is no mail
READ_TIMEOUT = 180.0          # s, an 'R n' answer that takes longer is stored as incomplete
END_SETTLE = 3.0              # s after the end marker: a later marker with the same number wins (quoted mail)
MAX_LIST_ROWS = 2000          # rows of one list block
MAX_REST = 2048               # text without line end kept: more is no list line (security hunt r42, DEV-Security)
_READ_CMD = re.compile(r'^\s*[Rr]\s+(\d{1,9})\s*$')
_WAITING = re.compile(r'(?:-->|=>|>|:|\?)\s*$')          # end of a prompt / question that waits for input


def box_key(call: str) -> str:
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


class _Chan:
    __slots__ = ('own', 'box', 'rest', 'fmt', 'rows', 'read_nr', 'read_lines', 'read_bytes', 'read_t0',
                 'read_end_at', 'read_end_t', 'read_end_kind', 'read_other_marker', 'loose')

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
        self.read_end_kind = ''     # 'marker' (format's end line) or 'prompt' (unknown box)
        self.read_other_marker = False  # an end marker of another number: a prompt does not make it complete
        self.loose = []             # rows of a possible list without rule line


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
        if len(ch.rest) > MAX_REST:
            # endless text without a line end: never kept or parsed as a whole (time and memory); a mail being
            # read keeps it as a line (bounded by MAX_MSG_BYTES), a list ends here
            if ch.read_nr is not None:
                self._line(ch, ch.rest)
            else:
                self._close_foreign(ch)
            ch.rest = ''
        if ch.rest and is_prompt(ch.rest):      # the prompt has no line end: it waits for input
            if ch.read_nr is not None:
                self._read_end(ch, 'prompt')
            else:
                self._close_list(ch)            # the box is done with its list
                self._close_loose(ch)
        self._check_read_timeout(ch)

    def feed_tx(self, key, own: str, box: str, text: str):
        if not text or not self._enabled():
            return
        ch = self._chan(key, own, box)
        if _WAITING.search(ch.rest):
            # the box waits for input after a line without line end, e.g. the page stop of a PoPT box
            # (cli_sidestop, 20 lines by default: ' # (A)=Cancel, (R)=Read, (Return)=continue -->'); its next
            # output starts a new line, else the first row of every further page was lost (KOORDINATION>GUI-97)
            ch.rest = ''
        for line in str(text).replace('\r\n', '\r').replace('\n', '\r').split('\r'):
            if not line.strip():
                continue
            m = _READ_CMD.match(line)
            self._close_list(ch)
            self._close_loose(ch)
            if ch.read_nr is not None:
                self._finish_read(ch, complete=False)
            if m:
                ch.read_nr = int(m.group(1))
                ch.read_lines, ch.read_bytes, ch.read_t0 = [], 0, self._clock()
                ch.read_end_at, ch.read_end_kind, ch.read_other_marker = None, '', False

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
                end_nr = fmt.read_end(line)
                if end_nr == ch.read_nr:
                    # the last marker with this number counts: a quoted mail may carry one (DEV-BBS hint)
                    self._read_end(ch, 'marker')
                    ch.read_lines.append(line)
                    return
                if end_nr is not None:
                    ch.read_other_marker = True
            if is_prompt(line):
                self._read_end(ch, 'prompt')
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
                ch.loose = []               # a known format wins
                ch.fmt, ch.rows = fmt, []
                return
        row = parse_loose(line)
        if row is not None:
            if len(ch.loose) < MAX_LIST_ROWS:
                ch.loose.append(row)
            return
        self._close_loose(ch)

    def _close_foreign(self, ch: _Chan):
        self._close_list(ch)
        self._close_loose(ch)

    def _read_end(self, ch: _Chan, kind: str):
        """ an end seen: the marker of the box format always counts, a prompt only without a marker """
        if kind == 'prompt' and ch.read_end_kind == 'marker':
            return
        ch.read_end_at, ch.read_end_t, ch.read_end_kind = len(ch.read_lines), self._clock(), kind

    def _close_loose(self, ch: _Chan):
        rows, ch.loose = ch.loose, []
        if not loose_block_ok(rows):
            return                          # too few or unclear lines: nothing is guessed
        store = self._store_for(ch.own)
        if store is None:
            return
        try:
            store.merge_rows(ch.box, rows)
        except OSError as ex:
            logger.warning(f"Box mail: list of {ch.box} not stored: {ex}")
            return
        self._changed(ch)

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
        nr, lines, kind = ch.read_nr, ch.read_lines, ch.read_end_kind
        if ch.read_end_at is not None:
            lines = lines[:ch.read_end_at]
            complete = kind == 'marker' or not ch.read_other_marker
        ch.read_nr, ch.read_lines, ch.read_bytes, ch.read_end_at, ch.read_end_kind = None, [], 0, None, ''
        ch.read_other_marker = False
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if nr is None or not lines:
            return
        if kind != 'marker' and sum(1 for ln in lines if ln.strip()) < MIN_INCOMPLETE_LINES:
            return                  # 'not found' and the like: an answer this short is no mail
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
        self._close_loose(ch)
        if ch.read_nr is not None:
            self._finish_read(ch, complete=False)

    def _changed(self, ch: _Chan):
        self.changes += 1
        self.last_box = (ch.own, ch.box)
