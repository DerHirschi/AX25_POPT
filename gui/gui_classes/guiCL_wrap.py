"""
    PoPT - a label that wraps at the width its frame has, without swinging (KOORDINATION>GUI-2-200, R83, B find).

    The usual form  frame.bind('<Configure>', lambda e: label.configure(wraplength=e.width - pad))  is a loop: the
    new wrap changes the label's requested size, so the frame changes size, so a new <Configure> comes. Where the
    label helps to decide the width of its column there may be no point of rest: on macOS the digipeater page
    (NL, "Stroomregeling") swung between two sizes for minutes at 98 % CPU, the last word jumping a line up and
    down.

        follow_wrap(frame, (label,), lambda width: max(200, width - 24))
        set_wrap(label, wrap, frame_width)          # from an own <Configure> handler
        allow_switch(bar, 'lines', two, bar.wrapped, width)   # a layout switch (one line / two) the same way

    set_wrap breaks every loop - it cannot swing:
      - the same wrap at the same frame width asked for the third time within a second is a swing: the
        smallest of the values is kept (a narrower label cannot widen the frame) and the label stays locked while
        the frame only shows widths of that swing; a new width (the user resizes) frees it;
      - after MAX_CHANGES changes in SWING_S seconds only a width not seen in them is followed - a loop of any
        length that comes back ends there; a window converging to its content still gets its next real size.
    No timers (after()): nothing runs later, the next real <Configure> carries on.
"""
import time
import tkinter as tk

HISTORY = 256               # changes remembered per value (those of the last SWING_S s count)
SWING_REPEAT = 3            # the same (width, value) applied this often in SWING_S s is a swing - a window resized
                            # back to a size it had (fit reports visit 1280/1536 twice) is not
MAX_CHANGES = 30            # changes per value in SWING_S s, then only to widths not seen in them: a window that
                            # shrinks to its content converges in 30+ steps (lost banner, GUI-2-176) and must
                            # still follow the next real size
SWING_S = 1.0
GUARD_ATTR = '_popt_wrap_guard'


class _Guard:
    __slots__ = ('hist', 'times', 'locked', 'swings')

    def __init__(self):
        self.hist = []          # [(frame width, value, monotonic time)] of the last changes
        self.times = []         # monotonic times of the last changes
        self.locked = None      # frame widths of a swing: while only these come, the wrap stays
        self.swings = 0         # swings broken (tests, diagnosis)


def guard_of(widget, name: str = 'wrap') -> _Guard:
    """ the guard of one value of widget (name: 'wrap' for the wrap length, else the caller's own switch) """
    guards = getattr(widget, GUARD_ATTR, None)
    if guards is None:
        guards = {}
        setattr(widget, GUARD_ATTR, guards)
    return guards.setdefault(name, _Guard())


def current_wrap(label) -> int:
    try:
        return int(float(str(label.cget('wraplength')) or 0))
    except (tk.TclError, ValueError):
        return 0


def decide(guard: _Guard, value, now_value, width: int, keep=min):
    """ the value to set for a wish of value at the frame width width, or None (leave it at now_value).
    A swing - the same value at the same width for the SWING_REPEAT-th time within SWING_S s - takes keep() of its
    values (the narrower layout) and locks while only those widths come; a new width frees it. At most MAX_CHANGES in
    SWING_S s. The caller applies the value and calls record(). """
    if value == now_value:
        return None
    if guard.locked is not None:
        if width in guard.locked:
            return None
        guard.locked = None                     # a new width from outside: follow again
    now = time.monotonic()
    guard.times = [t for t in guard.times if now - t < SWING_S]
    recent = [(f, v) for f, v, t in guard.hist if now - t < SWING_S]
    if len(guard.times) >= MAX_CHANGES and any(f == width for f, _v in recent):
        return None                             # a loop that keeps coming back ends here
    if recent.count((width, value)) >= SWING_REPEAT - 1:
        # a swing: keep() of its values (the narrower layout), locked while only its widths come
        guard.swings += 1
        guard.locked = {f for f, _v in recent} | {width}
        value = keep([v for _f, v in recent] + [value, now_value])
        if value == now_value:
            return None
    return value


def record(guard: _Guard, value, width: int):
    now = time.monotonic()
    guard.times.append(now)
    guard.hist = (guard.hist + [(int(width), value, now)])[-HISTORY:]


def set_wrap(label, wrap, width=None) -> bool:
    """ label wraps at wrap px; width: the frame width that asked for it (None: wrap itself). True when changed """
    wrap = int(wrap)
    width = wrap if width is None else int(width)
    guard = guard_of(label)
    value = decide(guard, wrap, current_wrap(label), width)
    if value is None:
        return False
    try:
        label.configure(wraplength=value)
    except tk.TclError:
        return False
    record(guard, value, width)
    return True


def allow_switch(widget, name: str, value, now_value, width: int, keep=max):
    """ a layout switch of widget (name) through the same guard: the value to apply or None. keep: the value a
    swing stays at (default max: True = the narrower layout, e.g. two lines) - the caller applies it and the
    guard records it """
    guard = guard_of(widget, name)
    result = decide(guard, value, now_value, int(width), keep)
    if result is not None:
        record(guard, result, width)
    return result


def follow_wrap(source, labels, wrap_of, add='+'):
    """ the labels wrap at wrap_of(width of source) on every <Configure> of source - through set_wrap """
    labels = tuple(labels)

    def configure(event):
        try:
            width = int(event.width)
        except (TypeError, ValueError):
            return
        wrap = int(wrap_of(width))
        for label in labels:
            set_wrap(label, wrap, width)
    return source.bind('<Configure>', configure, add=add)
