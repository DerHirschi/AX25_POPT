"""
PRIO 90 (R64, doc/protokolle/bbs_mail_fusszeile.md E6): the grey preview of the mail footer in the compose window -
Tk-free. The block is never part of the editor's text: the core adds it at sending (bbs_footer_out). The preview
comes only from the query bbs.footer_preview(typ, encoding) of DEV-BBS -> {text ('' when off), on}, asked
asynchronously (ui_access.core_query_then) once per type / encoding; a text with 7PLUS code gets no block
(spec 3.2), so the preview hides while the body has one.
"""
import logging
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

QUERY = 'bbs.footer_preview'
TYPS = ('P', 'B')
SEVENPLUS_MARK = 'go_7+.'       # as bbs.bbs_footer_out.SEVENPLUS_MARK: any case (spec 3.2)


def has_7plus(text) -> bool:
    return SEVENPLUS_MARK in str(text or '').lower()


def shown_text(text) -> str:
    """ the block as the preview shows it: '\n' lines, without the empty lines in front of the separator """
    return str(text or '').replace('\r', '\n').lstrip('\n').rstrip('\n')


class FooterPreview:
    """ ask(name, done, **args) -> job (ui_access.core_query_then bound to the window's owner; 0 = not sent);
        show(text) puts the grey preview ('' = hidden). update() is cheap: it asks the core only for a type /
        encoding not known yet and not asked yet """

    def __init__(self, ask, show):
        self._ask = ask
        self._show = show
        self._known = {}            # (typ, encoding) -> shown text ('' when off)
        self._asked = set()         # (typ, encoding) sent, not answered yet
        self._key = None
        self._seven = False
        self._closed = False
        self._last = ''            # nothing shown at first

    @staticmethod
    def key_of(typ, encoding) -> tuple:
        typ = str(typ or 'P').strip().upper()
        return (typ if typ in TYPS else 'P'), str(encoding or 'UTF-8')

    def update(self, typ, encoding, body=''):
        if self._closed:
            return
        self._key = self.key_of(typ, encoding)
        self._seven = has_7plus(body)
        if self._key not in self._known and self._key not in self._asked:
            self._send(self._key)
        self._refresh()

    def body_changed(self, body):
        """ the editor's text changed: only the 7PLUS check, no query """
        seven = has_7plus(body)
        if seven != self._seven:
            self._seven = seven
            self._refresh()

    def _send(self, key):
        typ, encoding = key

        def done(ok, _error, result=None):
            self._asked.discard(key)
            if self._closed:
                return
            if ok and isinstance(result, Mapping):
                self._known[key] = shown_text(result.get('text')) if result.get('on') else ''
            else:
                self._known[key] = ''       # refused / no answer: no preview, asked again on the next window
            self._refresh()
        self._asked.add(key)
        try:
            job = self._ask(QUERY, done, typ=typ, encoding=encoding)
        except Exception as ex:     # a preview never breaks writing
            log_throttled(logger, logging.WARNING, ('gui_footer_preview', type(ex).__name__),
                          f"GUI: mail footer preview not asked: {ex!r}")
            job = 0
        if not job:
            self._asked.discard(key)
            self._known.setdefault(key, '')

    def text(self) -> str:
        if self._seven or self._key is None:
            return ''
        return self._known.get(self._key, '')

    def _refresh(self):
        text = self.text()
        if text != self._last:
            self._last = text
            self._show(text)

    def close(self):
        """ the window goes: a later answer shows nothing """
        self._closed = True


__all__ = ['QUERY', 'FooterPreview', 'has_7plus', 'shown_text']
