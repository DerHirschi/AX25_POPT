"""
Tk-free logic of the window "User DB sync" (PRIO 92, plan USERDB>KOORDINATION-169): one partner, opened from
the QSO window's right-click menu. Everything goes over the facade udbsync.* (UserDB/userdb_sync_ui_port.py)
through a port with two functions, so tests use a fake one:

    port.query(name, **args)        -> plain data, None if refused or not answered
    port.call(name, done, **args)   -> job id (0 = not sent); done(ok, error, result) later in the Tk thread

The model never holds a key: key_new's result goes straight to on_key(key) (shown once by the window) and is not
kept, not logged. Texts come from tr(key) (cfg/string_tab_userdb.py, sync_win_*).
"""
import time
from collections.abc import Mapping, Sequence

PAGE = 15                       # rows of the table (no scroll bar: paging)
POLL_S = 1.0                    # link state is asked again every second ...
POLL_MAX_S = 130.0              # ... only while a fetch runs (requested / receiving), at most this long
BUSY_STATES = ('requested', 'receiving')
APPLY_ACTIONS = ('new', 'replace', 'clear', 'tomb')  # = merge.APPLY_ACTIONS (tomb keeps a clearing); others greyed
COLUMNS = ('call', 'field', 'value', 'old', 'src', 'action')
ROW_TEXT_MAX = 40               # a cell as the table shows it


def _cell(text) -> str:
    text = str(text if text is not None else '')
    return text if len(text) <= ROW_TEXT_MAX else text[:ROW_TEXT_MAX - 1] + '…'


class SyncModel:
    def __init__(self, port, call: str, tr, clock=time.monotonic):
        self._port = port
        self._tr = tr
        self._clock = clock
        self.call = str(call or '').strip().upper()
        self.link = {}                  # udbsync.link
        self.reviews = []               # udbsync.reviews(partner) of this partner
        self.review_id = 0              # the preview shown (0: none)
        self.total = 0
        self.offset = 0                 # first row of the page
        self.rows = []                  # [(index, [call, field, value, old, src, action], selectable)]
        self.selected = set()           # indexes of the review chosen to apply
        self.message = ''               # last answer for the status line
        self.message_ok = True
        self._poll_until = 0.0
        self._jobs = 0                  # commands still waiting for their answer
        self._page_cache = {}           # offset -> review() page (facade pages are larger than ours)
        self._newest_seen = 0           # newest preview id seen: a newer one is shown at once
        self.on_change = None           # the window: called after a command's answer (it draws again)

    # ------------------------------------------------------------------ reading
    def refresh(self):
        """ link state and the previews of this partner again; keeps the shown preview if it is still there """
        link = self._port.query('udbsync.link', call=self.call)
        self.link = dict(link) if isinstance(link, Mapping) else {}
        revs = self._port.query('udbsync.reviews', partner=self.call)
        self.reviews = [dict(r) for r in revs if isinstance(r, Mapping)] \
            if isinstance(revs, Sequence) and not isinstance(revs, str) else []
        ids = [r.get('id') for r in self.reviews]
        newest = max(ids) if ids else 0
        if newest != self._newest_seen or self.review_id not in ids:
            self._newest_seen = newest
            self.show_review(newest)        # always the partner's newest preview (interop B1)
        if self.link.get('state') not in BUSY_STATES and not self._jobs:
            self._poll_until = 0.0

    def show_review(self, rid: int):
        """ shows the preview rid from its first row; selection: every row that would change something """
        self.review_id = int(rid or 0)
        self.offset, self.total, self.rows = 0, 0, []
        self.selected = set()
        self._page_cache = {}
        if not self.review_id:
            return
        self._load_page(0)
        # all applicable rows of the whole preview are chosen at the start (the sysop takes out what he does not want)
        offset = 0
        while offset < self.total:
            page = self._facade_page(offset)
            if page is None:
                break
            items = page.get('items') or []
            for n, item in enumerate(items):
                if self._selectable(item):
                    self.selected.add(offset + n)
            if not items:
                break
            offset += len(items)

    def _facade_page(self, offset: int):
        if offset not in self._page_cache:
            page = self._port.query('udbsync.review', id=self.review_id, offset=offset)
            if not isinstance(page, Mapping) or page.get('gone'):
                return None
            self._page_cache[offset] = page
        return self._page_cache[offset]

    def _load_page(self, offset: int):
        """ PAGE rows from offset; the facade answers up to 200 rows a page: our page is cut from it """
        base = 0
        for start in sorted(self._page_cache, reverse=True):
            if start <= offset:
                base = start
                break
        page = self._facade_page(base)
        if page is not None and offset >= base + len(page.get('items') or []) and page.get('more'):
            base = base + len(page.get('items') or [])
            page = self._facade_page(base)
        if page is None:
            self.review_id, self.total, self.rows, self.offset = 0, 0, [], 0
            return
        self.total = int(page.get('total') or 0)
        items = (page.get('items') or [])[offset - base:offset - base + PAGE]
        self.offset = offset
        self.rows = [(offset + n, [_cell(it[0]), _cell(it[1]), _cell(it[2]), _cell(it[3]), _cell(it[4]),
                                   self.action_text(it[6])], self._selectable(it))
                     for n, it in enumerate(items)]

    @staticmethod
    def _selectable(item) -> bool:
        return len(item) > 6 and item[6] in APPLY_ACTIONS

    def action_text(self, action) -> str:
        key = f'sync_win_act_{action}'
        text = self._tr(key)
        return text if text != key else str(action)

    # ------------------------------------------------------------------ paging and choosing
    def can_prev(self) -> bool:
        return self.offset > 0

    def can_next(self) -> bool:
        return self.offset + PAGE < self.total

    def prev_page(self):
        if self.can_prev():
            self._load_page(max(0, self.offset - PAGE))

    def next_page(self):
        if self.can_next():
            self._load_page(self.offset + PAGE)

    def page_text(self) -> str:
        if not self.total:
            return ''
        return self._tr('sync_win_page').format(self.offset + 1, min(self.offset + PAGE, self.total), self.total)

    def toggle(self, index: int):
        row = next((r for r in self.rows if r[0] == index), None)
        if row is None or not row[2]:
            return
        if index in self.selected:
            self.selected.discard(index)
        else:
            self.selected.add(index)

    def select_page(self, on: bool):
        for index, _cells, selectable in self.rows:
            if selectable:
                (self.selected.add if on else self.selected.discard)(index)

    # ------------------------------------------------------------------ what the window shows
    def is_partner(self) -> bool:
        return bool(self.link.get('partner'))

    def header(self) -> str:
        if not self.is_partner():
            return self._tr('sync_win_no_partner').format(self.call)
        link = self.link
        parts = [self._tr('sync_win_state_' + str(link.get('state') or 'idle'))]
        parts.append(self._tr('sync_win_link_on' if link.get('link') else 'sync_win_link_off'))
        if link.get('key_set'):
            parts.append(self._tr('sync_win_key_ok'))
        elif link.get('key_expected'):
            parts.append(self._tr('sync_win_key_missing'))
        else:
            parts.append(self._tr('sync_win_key_none'))
        if not link.get('enabled'):
            parts.append(self._tr('sync_win_disabled'))
        if link.get('error'):
            parts.append(self.error_text(str(link['error'])))
        return ' · '.join(parts)

    def error_text(self, code: str) -> str:
        """ the hub's link error (timeout, signature, nak:<why>, ...) as a sentence; unknown ones as they are """
        key = 'sync_win_err_' + code.split(':', 1)[-1].replace('-', '_') if code.startswith('nak:') \
            else 'sync_win_err_' + code
        text = self._tr(key)
        return text if text != key else self._tr('sync_win_error').format(code)

    def summary_text(self) -> str:
        rev = next((r for r in self.reviews if r.get('id') == self.review_id), None)
        if rev is None:
            return self._tr('sync_win_no_review')
        kind = self._tr('sync_win_kind_' + str(rev.get('kind') or 'fetch'))
        counts = ', '.join(f"{self.action_text(a)} {n}" for a, n in sorted((rev.get('summary') or {}).items()))
        text = f"{kind}: {int(rev.get('n') or 0)} ({counts})" if counts else f"{kind}: {int(rev.get('n') or 0)}"
        if rev.get('skipped'):
            text += ' ' + self._tr('sync_win_skipped').format(int(rev['skipped']))
        return text

    def actions(self) -> dict:
        """ which buttons work now """
        partner = self.is_partner()
        ready = partner and bool(self.link.get('enabled')) and bool(self.link.get('link')) \
            and self.link.get('state') not in BUSY_STATES and not self._jobs
        key_ok = bool(self.link.get('key_set')) or not self.link.get('key_expected')
        return {'register': not partner and bool(self.call) and not self._jobs,
                'fetch': ready and key_ok, 'offer': ready and key_ok,
                'key_new': partner and not self._jobs, 'key_set': partner and not self._jobs,
                'apply': bool(self.review_id) and bool(self.selected) and not self._jobs,
                'discard': bool(self.review_id) and not self._jobs}

    # ------------------------------------------------------------------ commands
    def _send(self, name: str, on_ok=None, **args) -> bool:
        def done(ok, error, result=None):
            self._jobs = max(0, self._jobs - 1)
            if ok:
                if on_ok is not None:
                    on_ok(result)
            else:
                self._say(self._error_text(error), ok=False)
            self.refresh()
            if self.on_change is not None:
                self.on_change()
        self._jobs += 1                 # before the call: a port may answer at once (done inside call)
        job = self._port.call(name, done, **args)
        if not job:
            self._jobs = max(0, self._jobs - 1)
            self._say(self._tr('sync_win_not_sent'), ok=False)
            return False
        return True

    def _error_text(self, error) -> str:
        """ the text of a facade error key (uds_*); anything else (refused, no core) as a general failure """
        key = str(error or '')
        text = self._tr(key) if key.startswith('uds_') else key
        return text if key.startswith('uds_') and text != key else self._tr('sync_win_failed')

    def _say(self, text: str, ok: bool = True):
        self.message, self.message_ok = str(text or ''), bool(ok)

    def register(self):
        """ E4: the station becomes a partner (default rank cap, on) - the window asked the sysop first """
        self._send('udbsync.partner_set', lambda _r: self._say(self._tr('sync_win_registered')), call=self.call)

    def fetch(self, full: bool = False):
        self._poll_until = self._clock() + POLL_MAX_S
        if not self._send('udbsync.fetch', lambda _r: self._say(self._tr('sync_win_fetch_sent')),
                          call=self.call, full=bool(full)):
            self._poll_until = 0.0

    def offer(self, full: bool = False):
        self._send('udbsync.offer', lambda _r: self._say(self._tr('sync_win_offer_sent')), call=self.call,
                   full=bool(full))

    def apply(self):
        if not self.review_id:
            return
        chosen = sorted(self.selected)
        self._send('udbsync.apply', lambda r: self._say(self._tr('sync_win_applied').format(
            int((r if isinstance(r, Mapping) else {}).get('changed') or 0))), id=self.review_id, selected=chosen)

    def discard(self):
        if self.review_id:
            self._send('udbsync.discard', lambda _r: self._say(self._tr('sync_win_discarded')), id=self.review_id)

    def key_new(self, on_key):
        """ on_key(key) once with the new key (the window shows it, nothing keeps it) """
        def got(result):
            key = result.get('key') if isinstance(result, Mapping) else None
            if key:
                on_key(str(key))
            self._say(self._tr('sync_win_key_made'))
        self._send('udbsync.key_new', got, call=self.call)

    def key_set(self, key: str):
        self._send('udbsync.key_set', lambda _r: self._say(self._tr('sync_win_key_stored')), call=self.call,
                   key=str(key or ''))

    def needs_key_confirm(self) -> bool:
        """ a key is there: making or setting a new one replaces it (the window asks first) """
        return bool(self.link.get('key_set'))

    # ------------------------------------------------------------------ polling
    def should_poll(self) -> bool:
        """ ask the link state again in POLL_S: only while a fetch runs, at most POLL_MAX_S after it started """
        if self._clock() >= self._poll_until:
            return False
        return self.link.get('state') in BUSY_STATES or bool(self._jobs)
