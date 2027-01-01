"""
A12 / PRIO 169 part b (SKIZZE_P169 v2.3/v2.6, CORE>GUI-65/66): the input (pre-write) text of a channel is shared
through the core - every GUI (local and remote) reads pre.get(ch_id) and writes pre.set(ch_id, text, base_rev,
sent); the last writer wins. sent is the number of characters at the start of the text already sent (the green
'send' part and the field's input_win_index): Enter in another GUI goes on after it, nothing is sent twice.

    share = PreShare(gui)               # gui: the main window (ui_access owner), see the hooks below
    share.show(ch_id)                   # the channel is shown now: its text from the core (async)
    share.typed(ch_id)                  # a key in the field: written 2 s after the last key (tick)
    share.flush(ch_id, force=False)     # at once if typed (channel switch, save); force: after a send (sent moved)
    share.tick()                        # 1-s tasker; the first one reads the channel shown and every channel with
                                        # an own text from before (the one take-over, CORE>GUI-66 2)
    share.changed(ch_id, rev, by)       # event pre_changed
    share.take(ch_id)                   # the hint's button 'Take over'
    share.keep_local()                  # False: the GUI's own copy (gui_channel_vars input_win) stays empty

The main window gives (Tk side, gui/guiMain/frames/guiMain_PreTxtFrame.py):
    gui.pre_text(ch_id)           -> (text, sent)     the field of the channel shown, else the channel's ChVars
    gui.pre_apply(ch_id, text, sent)                  into the field / the ChVars, sent part marked
    gui.pre_hint(ch_id, by)                           the hint line (by None: away again)
    gui.pre_note(ch_id, length)                       the 'too long to share' line (None: away again)
    gui.pre_focused(ch_id)        -> bool             the field of that channel has the focus
    gui.pre_local_channels()      -> [ch_id]          channels whose own copy has a text (at the first tick)
    gui.channel_index                                 the channel shown
A change of another GUI is taken at once unless the field of that channel has the focus: then one hint line with
a button (no dialog). An own change comes back as pre_changed with the rev of its own answer: not shown as foreign.
A text longer than the core takes (PARAM_MAX_PRE_LEN characters, checked in the core; KOORDINATION GUI-605) is
not sent and not cut: one note line above the field says so (gui.pre_note), the GUI keeps that channel's text as its
own copy, and it is shared again as soon as it fits.
Channel 0 (no channel, UI send) is not shared (the core refuses it). A core without pre.get (before A12): nothing
here, the field as before (own copy). A refusal of a channel (a network operator off his channels, a viewer):
that channel is not shared any more in this session, its text stays the GUI's own.
Tk-free, Python >= 3.8.
"""
import logging
import time

from cfg.constant import PARAM_MAX_PRE_LEN
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from gui.guiMain.ui_access import core_call_result, core_query_async, has_query, remote

DELAY_S = 2.0           # written this long after the last key (SKIZZE_P169 v2.6), not per key
MAX_CHARS = PARAM_MAX_PRE_LEN   # the most the core takes (characters, KOORDINATION GUI-605)
BAD_CHAR = -1           # pre_note: the text has a control character the core does not take (only newline and tab)
THROTTLED = 'too many changes'  # pre.set from the net over its rate (A12 review): sent again at the next tick, no note
GET, SET = 'pre.get', 'pre.set'


def index_to_offset(text: str, index) -> int:
    """ a Tk index 'line.col' of text -> characters from its start (clamped to the text) """
    try:
        line, col = (int(part) for part in str(index).split('.', 1))
    except (TypeError, ValueError):
        return len(text)
    lines = text.split('\n')
    if line < 1:
        return 0
    if line > len(lines):
        return len(text)
    return min(len(text), sum(len(one) + 1 for one in lines[:line - 1]) + max(0, min(col, len(lines[line - 1]))))


def offset_to_index(text: str, offset: int) -> str:
    """ characters from the start of text -> its Tk index 'line.col' """
    offset = max(0, min(int(offset), len(text)))
    head = text[:offset]
    line = head.count('\n') + 1
    col = len(head) - (head.rfind('\n') + 1)
    return f"{line}.{col}"


class PreShare:
    def __init__(self, gui, now=time.monotonic):
        self._gui = gui
        self._now = now
        self.available = None           # None: not asked yet; False: a core without pre.get (the old way)
        self.rev = {}                   # ch_id -> rev this GUI shows
        self._mine = {}                 # ch_id -> revs of its own pre.set answers
        self._dirty = {}                # ch_id -> time of the last key, not written yet
        self._writing = set()           # ch_id with a pre.set on its way
        self._again = set()             # ch_id typed while its pre.set was on its way: written after it
        self._getting = set()
        self.closed = set()             # ch_id refused: not shared in this session
        self.hints = {}                 # ch_id -> by of a foreign change waiting (the field had the focus)
        self.too_long = {}              # ch_id -> length of a text the core would not take: not shared, kept here
        self._first = True
        self._later = set()             # ch_id whose pre.get could not go out async yet: asked at the next tick
        self._get_again = {}            # ch_id -> AskAgain: a pre.get without answer (timeout), asked again once due

    # ------------------------------------------------------------------ state
    def on(self) -> bool:
        if self.available is None:
            self.available = bool(has_query(GET))
        return self.available

    def keep_local(self, ch_id=None) -> bool:
        """ the GUI keeps its own copy of a channel's text (gui_channel_vars) only where it is not shared: no
        sharing at all, channel 0, a refused channel, a text too long for the core """
        if not self.on():
            return True
        return ch_id is not None and (not ch_id or ch_id in self.closed or ch_id in self.too_long)

    def _shared(self, ch_id) -> bool:
        return bool(ch_id) and ch_id not in self.closed and self.on()

    def _refused(self, ch_id, why):
        if 'unknown query' in str(why or '') or 'unknown command' in str(why or ''):
            self.available = False          # the login said yes, the core not: the old way
            return
        if THROTTLED in str(why or ''):     # CORE>GUI (A12 review): 60 changes a minute per account from the
            logger.debug(f"Input window: channel {ch_id}: pre-write text throttled, sent again")    # net
            return
        if _stays(why):
            self.closed.add(ch_id)
            self._dirty.pop(ch_id, None)
            logger.info(f"Input window: channel {ch_id}: pre-write text not shared: {why}")
        else:
            log_throttled(logger, logging.WARNING, ('pre_share', ch_id),
                          f"Input window: channel {ch_id}: pre-write text: {why}")

    # ------------------------------------------------------------------ read
    def show(self, ch_id):
        """ the channel is shown: its text from the core """
        ch_id = int(ch_id or 0)
        if not self._shared(ch_id) or ch_id in self._getting or ch_id in self._dirty:
            return
        self._getting.add(ch_id)
        if not core_query_async(self._gui, GET, lambda ok, why, res: self._came(ch_id, ok, why, res), ch_id=ch_id):
            # PRIO 167 (A12 head, test_arch_no_blocking_query_in_loops): never the blocking way from the Tk thread -
            # the first tick asks every channel; no async way now (no collector yet): asked again at the next tick
            self._getting.discard(ch_id)
            self._later.add(ch_id)

    def _came(self, ch_id, ok, why, res):
        self._getting.discard(ch_id)
        if not ok or not isinstance(res, dict):
            self._refused(ch_id, why)
            if ch_id not in self.closed and self.available is not False and THROTTLED not in str(why or ''):
                # VOLLLAUF R83a (NETMAP-LEER R73): a timeout / lost line is 'unknown' - asked again, waiting longer
                from gui.guiMain.ask_again import AskAgain
                self._get_again.setdefault(ch_id, AskAgain(clock=self._now)).failed()
                self._later.add(ch_id)
            return
        self._get_again.pop(ch_id, None)
        rev = _int(res.get('rev'))
        text = str(res.get('text') or '')
        if ch_id in self._dirty or ch_id in self._writing:
            return                          # typed meanwhile: this GUI writes next, the last writer wins
        if ch_id in self.too_long:
            return                          # the own text here is too long to share: it stays as it is
        if not rev and not text and self._move_old(ch_id):
            return
        if rev == self.rev.get(ch_id) and rev:
            return
        self.rev[ch_id] = rev
        self.hints.pop(ch_id, None)
        self._gui.pre_hint(ch_id, None)
        self._gui.pre_apply(ch_id, text, _sent(res.get('sent'), text))

    def _move_old(self, ch_id) -> bool:
        """ CORE>GUI-66 2: the core has no text yet (rev 0) and the local GUI has one of its own from before:
        written once, then the own copy stays empty (keep_local) """
        if remote(self._gui):
            return False
        text, _sent_now = self._gui.pre_text(ch_id)
        if not text:
            return False
        self._write(ch_id)
        return True

    # ------------------------------------------------------------------ write
    def typed(self, ch_id):
        ch_id = int(ch_id or 0)
        if not self._shared(ch_id):
            return
        self._dirty[ch_id] = self._now()
        if ch_id in self._writing:
            self._again.add(ch_id)

    def tick(self):
        if self._first:
            self._first = False
            if self.on():
                now_ch = int(getattr(self._gui, 'channel_index', 0) or 0)
                for ch_id in [now_ch] + [ch for ch in self._gui.pre_local_channels() if ch != now_ch]:
                    self.show(ch_id)
        elif self._later:
            later, self._later = self._later, set()
            for ch_id in sorted(later):
                again = self._get_again.get(ch_id)
                if again is not None and not again.due():
                    self._later.add(ch_id)          # VOLLLAUF R83a (ask_again): waits, growing up to MAX_S
                    continue
                self.show(ch_id)
        now = self._now()
        for ch_id, when in list(self._dirty.items()):
            if now - when >= DELAY_S and ch_id not in self._writing:
                self._write(ch_id)

    def flush(self, ch_id, force=False):
        ch_id = int(ch_id or 0)
        if not self._shared(ch_id) or not (force or ch_id in self._dirty):
            return
        if ch_id in self._writing:
            self._again.add(ch_id)
            return
        self._write(ch_id)

    def _write(self, ch_id):
        self._dirty.pop(ch_id, None)
        text, sent = self._gui.pre_text(ch_id)
        why = len(text) if len(text) > MAX_CHARS else (BAD_CHAR if has_bad_char(text) else None)
        if why is not None:
            if self.too_long.get(ch_id) != why:
                self.too_long[ch_id] = why
                self._gui.pre_note(ch_id, why)          # said, not cut or cleaned: the other GUIs do not see it
            return
        if self.too_long.pop(ch_id, None) is not None:
            self._gui.pre_note(ch_id, None)
        self._writing.add(ch_id)
        job = core_call_result(self._gui, SET, lambda ok, why, res: self._written(ch_id, ok, why, res),
                               ch_id=ch_id, text=text, base_rev=self.rev.get(ch_id, 0), sent=sent)
        if not job:
            self._writing.discard(ch_id)
            self._dirty[ch_id] = self._now()        # no connection now: tried again in the next tick

    def _written(self, ch_id, ok, why, res):
        self._writing.discard(ch_id)
        if not ok or not isinstance(res, dict):
            self._refused(ch_id, why)
            if ch_id not in self.closed and self.available is not False:
                self._dirty.setdefault(ch_id, self._now())
            return
        rev = _int(res.get('rev'))
        self.rev[ch_id] = rev
        self._mine.setdefault(ch_id, set()).add(rev)
        self.hints.pop(ch_id, None)
        self._gui.pre_hint(ch_id, None)             # a foreign change waiting is overwritten now
        if res.get('overwrote'):
            logger.info(f"Input window: channel {ch_id}: pre-write text written over a change of another GUI")
        if ch_id in self._again:
            self._again.discard(ch_id)
            self._dirty.setdefault(ch_id, self._now())

    # ------------------------------------------------------------------ the others
    def changed(self, ch_id, rev, by=''):
        """ event pre_changed: another GUI wrote the text of the channel """
        ch_id, rev = int(ch_id or 0), _int(rev)
        if not self._shared(ch_id) or rev in self._mine.get(ch_id, ()) or rev == self.rev.get(ch_id):
            return
        if ch_id in self._writing:
            return                          # the own write on its way is the newer one
        if self._gui.pre_focused(ch_id):
            self.hints[ch_id] = str(by or '')
            self._gui.pre_hint(ch_id, self.hints[ch_id])
            return
        self._dirty.pop(ch_id, None)
        self.show(ch_id)

    def take(self, ch_id):
        """ the hint's button: the other GUI's text into the field (the own one not written is dropped) """
        ch_id = int(ch_id or 0)
        self._dirty.pop(ch_id, None)
        self._again.discard(ch_id)
        self.rev.pop(ch_id, None)
        self.show(ch_id)


def has_bad_char(text: str) -> bool:
    """ a control character the core refuses in pre.set (CORE>GUI: newline and tab only) """
    return any((ord(c) < 32 and c not in '\n\t') or ord(c) == 127 for c in text)


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _sent(value, text: str) -> int:
    """ as the core (CORE>GUI-66 1): not an int or out of 0..len(text): len(text) """
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= len(text):
        return len(text)
    return value


def _stays(why) -> bool:
    """ a refusal that stays for the session (channel rule, role, channel 0); a timeout or a lost line: again """
    text = str(why or '')
    return any(word in text for word in ('not readable', 'needs role', 'not shared'))
