"""
Tk-free list of the notification popup (gui/guiNotifyPopup.py, target 'popup' of core/notify).

Every message stays until it is confirmed: OK for one, "All OK" for all. A bounded list:
when full, the oldest unconfirmed message goes (and is counted).
"""
import time

from cfg.log_helpers import safe_text

LIST_MAX = 200          # messages in the window
ROW_MAX  = 160          # characters of one list row


class PopupList:
    def __init__(self, list_max: int = LIST_MAX):
        self._items = []            # [(time, text)]
        self._max = list_max
        self.lost = 0               # dropped because the list was full

    def add(self, items):
        """ items: [(time, text)] from core.notify.popup.take() """
        for when, text in items:
            self._items.append((float(when), str(text or '')))
        over = len(self._items) - self._max
        if over > 0:
            del self._items[:over]
            self.lost += over

    def __len__(self):
        return len(self._items)

    def rows(self) -> list:
        """ one line per message: 'HH:MM:SS  text | second line' (no control characters) """
        return [f"{time.strftime('%H:%M:%S', time.localtime(when))}  "
                f"{safe_text(' | '.join(p for p in text.split(chr(10)) if p.strip()), ROW_MAX)}"
                for when, text in self._items]

    def text(self, index: int) -> str:
        """ the whole message for the detail line: at most 20 lines, no control characters """
        if 0 <= index < len(self._items):
            lines = self._items[index][1].split('\n')[:20]
            return '\n'.join(safe_text(line, 300) for line in lines)
        return ''

    def ack(self, index: int) -> bool:
        if 0 <= index < len(self._items):
            del self._items[index]
            return True
        return False

    def ack_all(self):
        self._items.clear()
