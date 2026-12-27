""" Monitor pause without loss (user 22.12. ~19:20, KOORDINATION>GUI-103 point 3). No Tk.

While the monitor is paused, the frames that come go only into the monitor history (gui/guiMain/mon_history.py,
PRIO 111): the pause keeps the mark where it began and counts what the text monitor and the table would show -
no copies of the frames (they are held once, in the history). On resume the monitor is drawn again from the
history with the filter as it is then; nothing is dropped. A filter change during the pause draws the paused
view (the history up to the mark) again.

Never silent: the pause ends by itself when the held frames would reach a monitor limit (text lines, table rows,
or the history itself would let frames of the pause fall out); the caller then resumes and shows a hint (full() /
reason). Frames before and after a pause are not touched.
"""
from cfg.constant import MON_HISTORY_MAX, PARAM_MAX_MON_LEN, PARAM_MAX_MON_TREE_ITEMS

MAX_TEXT_LINES = PARAM_MAX_MON_LEN          # what the text monitor can keep of one resumed batch
MAX_TABLE_ROWS = PARAM_MAX_MON_TREE_ITEMS   # rows of the table monitor
MAX_RAW = MON_HISTORY_MAX                   # frames of the history: the pause ends before its first would go


class MonitorFreeze:
    def __init__(self, max_lines: int = MAX_TEXT_LINES, max_rows: int = MAX_TABLE_ROWS, max_raw: int = MAX_RAW):
        self._max_lines = max(1, int(max_lines))
        self._max_rows = max(1, int(max_rows))
        self._max_raw = max(1, int(max_raw))
        self.frozen = False
        self.mark = 0           # the history's mark at freeze(): the paused view ends there
        self._rows = 0          # frames that passed port switches and filter while paused
        self._lines = 0         # text lines they take
        self._raw = 0           # every frame that came (they all go into the history)

    # ---------------------------------------------------------------- state
    @property
    def held(self) -> int:
        """ frames held for the text monitor (shown at the switch) """
        return self._rows

    def full(self) -> bool:
        return self._lines >= self._max_lines or self._rows >= self._max_rows or self._raw >= self._max_raw

    def freeze(self, mark: int = 0):
        self.frozen = True
        self.mark = int(mark)
        self._rows = self._lines = self._raw = 0

    # ---------------------------------------------------------------- data
    def hold(self, rows: int, text_lines: int, raw: int = 0) -> bool:
        """ count one batch (rows passed the filter, their text lines, all frames); True when a limit is reached
        (the caller resumes at once) """
        self._rows += max(0, int(rows))
        self._lines += max(0, int(text_lines))
        self._raw += max(0, int(raw))
        return self.full()

    def thaw(self) -> tuple:
        """ (mark, rows, text lines) since freeze(); the pause ends """
        out = (self.mark, self._rows, self._lines)
        self.frozen = False
        self._rows = self._lines = self._raw = 0
        return out
