"""
TW-P147-3 (R75): a table read in pages, without waiting in the Tk thread. PageReader(owner, name).start(args,
on_page, done) asks the query page after page (offset/limit, the answer {rows, more, ...}) over ask_soon: one ticket
at a time, the next page asked when one came. on_page(rows so far, page) after every page - False stops the round
(nothing new); done(rows, last page) at the end. notes: the pages' notes, one per row (GUI-281). A new start or
close() makes an open round stale (its answers are dropped, its ticket cancelled). A stand-in without query_async
answers at once (bbs_async_snap.ask_soon).
"""
from gui.bbs_gui.bbs_async_snap import ask_soon
from gui.guiMain import ui_access


class PageReader:
    def __init__(self, owner, name: str, limit: int, pages_max: int):
        self._owner = owner
        self._name = name
        self._limit = int(limit)
        self._pages_max = int(pages_max)
        self._round = 0
        self._ticket = 0
        self._closed = False
        self.busy = False
        self.notes = []         # GUI-281: the pages' notes (bbs.fwd_queue_page T3), one per row of the round, {} else

    def start(self, args: dict, on_page=None, done=None):
        self._drop()
        self._round += 1
        self.busy = True
        self.notes = []
        self._ask(self._round, dict(args), 0, [], self._pages_max, on_page, done)

    def _ask(self, rnd, args, offset, rows, left, on_page, done):
        def came(ok, _error, page=None):
            if self._ticket > 0:
                self._ticket = 0
            if self._closed or rnd != self._round:
                return
            if not ok or not hasattr(page, 'get'):
                self.busy = False
                return
            got = list(page.get('rows') or ())
            rows.extend(got)
            notes = page.get('notes')
            self.notes.extend(notes if isinstance(notes, list) and len(notes) == len(got) else [{}] * len(got))
            if on_page is not None and on_page(rows, page) is False:
                self.busy = False
                return
            if page.get('more') and got and left > 1:
                self._ask(rnd, args, offset + len(got), rows, left - 1, on_page, done)
                return
            self.busy = False
            if done is not None:
                done(rows, page)
        self._ticket = 0
        ticket = ask_soon(self._owner, self._name, came, offset=offset, limit=self._limit, **args)
        if rnd == self._round and self.busy and ticket > 0:
            self._ticket = ticket

    def _drop(self):
        if self._ticket > 0:
            ui_access.core_query_cancel(self._owner, self._ticket)
        self._ticket = 0
        self.busy = False

    def close(self):
        self._closed = True
        self._round += 1
        self._drop()
