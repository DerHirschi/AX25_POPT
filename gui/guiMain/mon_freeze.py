""" Monitor pause without loss (user 22.12. ~19:20, KOORDINATION>GUI-103 point 3). No Tk.

While the monitor is paused, every frame that would go to the text monitor and to the table monitor is held here
in its order; on resume they all go out at once, nothing is dropped. The text monitor keeps every line of that
batch even past its line limit (MonitorFrame.monitor_q_task(keep_lines=...)).

Never silent: the pause ends by itself when the held frames would reach a monitor limit (text lines or table rows);
the caller then resumes and shows a hint (full() / reason). Frames before and after a pause are not touched.
"""
from cfg.constant import PARAM_MAX_MON_LEN, PARAM_MAX_MON_TREE_ITEMS

MAX_TEXT_LINES = PARAM_MAX_MON_LEN          # what the text monitor can keep of one resumed batch
MAX_TABLE_ROWS = PARAM_MAX_MON_TREE_ITEMS   # rows of the table monitor


class MonitorFreeze:
    def __init__(self, max_lines: int = MAX_TEXT_LINES, max_rows: int = MAX_TABLE_ROWS):
        self._max_lines = max(1, int(max_lines))
        self._max_rows = max(1, int(max_rows))
        self.frozen = False
        self._text = []         # frames for the text monitor (after port switches and main filter)
        self._table = []        # frames for the table monitor (the same list today, kept apart on purpose)
        self._lines = 0

    # ---------------------------------------------------------------- state
    @property
    def held(self) -> int:
        """ frames held for the text monitor (shown at the switch) """
        return len(self._text)

    def full(self) -> bool:
        return self._lines >= self._max_lines or len(self._table) >= self._max_rows

    def freeze(self):
        self.frozen = True

    # ---------------------------------------------------------------- data
    def hold(self, text_frames: list, table_frames: list, text_lines: int) -> bool:
        """ keep one batch in order; True when a limit is reached (the caller resumes at once) """
        self._text.extend(text_frames)
        self._table.extend(table_frames)
        self._lines += max(0, int(text_lines))
        return self.full()

    def thaw(self) -> tuple:
        """ (text frames, table frames, text lines) held since freeze(), in their order; the pause ends """
        out = (self._text, self._table, self._lines)
        self.frozen = False
        self._text, self._table, self._lines = [], [], 0
        return out
