"""
PRIO 111 (user, KOORDINATION>GUI-226, DEV-GUI/berichte/SKIZZE_PRIO111_MONITOR_FILTER_VERLAUF.md): the monitor
history of the main window - one store of the raw monitor frames (the dicts of the core's monitor stream, before
the port switches and the filter) and of the system lines, for the text monitor and the table alike. A change of
the filter, of a port switch or of a decoder switch draws the history again, filtered as it is now; so does the
end of a monitor pause (the pause keeps only a mark here, no copies: gui/guiMain/mon_freeze.py).

    hist = MonHistory()                 # MON_HISTORY_MAX entries, the oldest go
    hist.append(frame)                  # the tasker, every frame as it comes (also while paused)
    hist.add_sys(line)                  # a system line as the text monitor wrote it
    hist.mark()                         # the count so far (a pause starts here)
    plan = replay_plan(hist.entries(until), keep, MAX, MON_BATCH_TO_PROCESS)

Iterating a MonHistory gives the frames only (the table monitor, as the deque mon_pack_buff it replaces).
The GUI draws a plan one chunk per Tk round (gui/guiMain/frames/guiMain_MonFrame.py): no hang with a full
history. Tk-free, Python >= 3.8.
"""
from collections import deque

from cfg.constant import MON_HISTORY_MAX

SYS = 'sys'         # key of a system line entry: {'sys': 'SYS 12:00:00: *** text\n'}


def is_sys(entry) -> bool:
    return isinstance(entry, dict) and SYS in entry


class MonHistory:
    def __init__(self, maxlen: int = MON_HISTORY_MAX):
        self._items = deque(maxlen=max(1, int(maxlen)))
        self.total = 0              # entries ever added; the oldest one held is number total - len

    def __len__(self):
        return len(self._items)

    def __iter__(self):
        """ the frames (the table monitor iterates the buffer as before) """
        return (e for e in list(self._items) if not is_sys(e))

    @property
    def maxlen(self) -> int:
        return self._items.maxlen

    @property
    def dropped(self) -> int:
        """ entries that fell out at the front """
        return self.total - len(self._items)

    def append(self, frame: dict):
        self._items.append(frame)
        self.total += 1

    def add_sys(self, line: str):
        self._items.append({SYS: str(line)})
        self.total += 1

    def mark(self) -> int:
        return self.total

    def entries(self, until=None) -> list:
        """ the entries held, the oldest first; until: only those before that mark (a paused monitor) """
        items = list(self._items)
        if until is None:
            return items
        keep = int(until) - self.dropped
        return items[:max(0, keep)]

    def frames_after(self, mark) -> int:
        """ frames added since mark (still held or not) - a paused monitor ends before the oldest held would go """
        return max(0, self.total - int(mark))


def replay_plan(entries, keep, max_items: int, chunk: int) -> tuple:
    """ ([('frames', [frame, ...]) | ('sys', line)], shown frames, frames looked at): the newest max_items
    entries that pass keep(frame) (system lines always), in order, frames in chunks of at most chunk """
    chunk = max(1, int(chunk))
    picked, frames, shown = [], 0, 0
    for entry in reversed(entries):
        if len(picked) >= max_items:
            break
        if is_sys(entry):
            picked.append(entry)
            continue
        frames += 1
        if keep(entry):
            picked.append(entry)
            shown += 1
    picked.reverse()
    plan, batch = [], []
    for entry in picked:
        if is_sys(entry):
            if batch:
                plan.append(('frames', batch))
                batch = []
            plan.append((SYS, entry[SYS]))
            continue
        batch.append(entry)
        if len(batch) >= chunk:
            plan.append(('frames', batch))
            batch = []
    if batch:
        plan.append(('frames', batch))
    return plan, shown, frames


def frame_filter(port_on, mon_filter):
    """ keep(frame) for the main monitor: its port switched on (port_on: {port_id: var with get()}) and the
    monitor filter (None: every frame) - the same rule as the live path (GuiTasker._monitor_task) """
    def keep(frame) -> bool:
        var = port_on.get(frame.get('port', -1)) if port_on is not None else None
        if var is None or not var.get():
            return False
        return mon_filter is None or mon_filter.match(frame)
    return keep
