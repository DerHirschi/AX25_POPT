"""
Guestbook / shoutbox of the PoPT node CLI (PRIO list, KOORDINATION>CLI R35, sketch SKIZZE_SHOUTBOX.md):

    SHOUT <text>      write an entry (max. 140 characters, call and time from the connection)
    GUEST [n]         the newest n entries (default 10, max. 50)
    GUEST DEL <nr>    delete an entry (sysop, SYS login only)
    GUEST PIN <nr>    keep an entry for good / UNPIN <nr> again (sysop, SYS login only; KOORDINATION>BBS-277,
                      DB-52: pinned entries do not count on keep, at most 50); the list marks them with '*'

Off by default (guestbook cfg 'on', DEV-Config); while off both commands are not in the allowed list
(NodeCLI.get_allowed_cmds). The entries live in the database (table cli_guestbook, mixin of DEV-DB:
gb_add / gb_list / gb_total / gb_count / gb_delete). No database or a database error: ' # Not
available' (fail closed). Text from other stations: control characters removed, never variables
(env_vars=False); send_output spells out what the user encoding cannot show.
"""
import logging
import re
import textwrap
from datetime import datetime, timedelta

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase

GB_TEXT_MAX = 140
GB_LIST_DEFAULT = 10
GB_LIST_MAX = 50
# defaults of the guestbook cfg (DEV-Config: get_guestbook_cfg); everything off by default
GB_CFG_DEFAULT = {
    'on': False,
    'flood_interval_min': 10,       # one entry per call in this interval, 0 = no limit
    'flood_per_day': 5,             # entries per call in 24 h, 0 = no limit
    'keep': 50,                     # entries kept
}
_GB_CFG_RANGE = {'flood_interval_min': (0, 1440), 'flood_per_day': (0, 1000), 'keep': (1, 1000)}
_CTRL = re.compile(r'[\x00-\x1f\x7f-\x9f]')
_LINE_WIDTH = 79
_HEAD_WIDTH = 28                    # ' nnnn dd.mm. hh:mm CALL-----  '
GB_LOG_THROTTLE = Throttle()        # one line per error kind and minute (tests reset it)


def guestbook_cfg() -> dict:
    """ The guestbook settings with defaults and ranges; read at call time (the sysop may change them) """
    cfg = dict(GB_CFG_DEFAULT)
    try:
        from cfg.popt_config import POPT_CFG
        get = getattr(POPT_CFG, 'get_guestbook_cfg', None)
        stored = get() if callable(get) else None
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('cli_guestbook', 'cfg'), f'CLI: guestbook cfg not readable: {ex}', throttle=GB_LOG_THROTTLE)
        stored = None
    if isinstance(stored, dict):
        cfg['on'] = stored.get('on') is True
        for key, (low, high) in _GB_CFG_RANGE.items():
            try:
                cfg[key] = min(high, max(low, int(stored.get(key, cfg[key]))))
            except (TypeError, ValueError):
                pass        # unusable stored value: the default stays (checked in the tests)
    return cfg


def clean_text(text: str) -> str:
    """ One line: control characters out, runs of blanks to one """
    return ' '.join(_CTRL.sub(' ', str(text or '')).split())


class CliCmdGuestbook(CliModulBase):
    CLI_CMDS = (
        CliCmd('SHOUT', 3, 'cmd_shout', short='Guestbook: write an entry', area='info'),
        CliCmd('GUEST', 2, 'cmd_guest', short='Guestbook: the newest entries', area='info'),
    )

    # ---------------------------------------------------------------- helpers
    def _db(self):
        get = getattr(self._popt_handler, 'get_database', None)
        try:
            db = get() if callable(get) else None
        except Exception as ex:
            self._db_error('get_database', ex)
            return None
        if db is None or not callable(getattr(db, 'gb_add', None)):
            return None
        return db

    @staticmethod
    def _db_error(what: str, ex):
        log_throttled(logger, logging.ERROR, ('cli_guestbook', what, type(ex).__name__),
                      f'CLI: guestbook {what} failed: {ex}', throttle=GB_LOG_THROTTLE)

    def _text_arg(self) -> str:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words.append(str(el))
        return clean_text(' '.join(words))

    def _base_call(self) -> str:
        return str(self._connection.to_call_str or '').upper().split('-')[0]

    # ---------------------------------------------------------------- SHOUT
    def cmd_shout(self):
        cfg = guestbook_cfg()
        if not cfg['on']:
            return '\r # Guestbook is off\r'
        if getattr(self._cliMain, 'is_unproven_guest', lambda: True)():
            return '\r # Guests can only read the guestbook\r'
        text = self._text_arg()
        if not text:
            return f'\r # SHOUT <text>  (max. {GB_TEXT_MAX} characters)\r'
        if len(text) > GB_TEXT_MAX:
            return f'\r # Too long (max. {GB_TEXT_MAX} characters)\r'
        db = self._db()
        if db is None:
            return '\r # Not available\r'
        call = self._base_call()
        now = datetime.now().replace(microsecond=0)
        try:
            # gb_count is None when the database is off (DB>CLI-1): no entry then (fail closed)
            if cfg['flood_interval_min']:
                recent = db.gb_count(call, now - timedelta(minutes=cfg['flood_interval_min']))
                if recent is None:
                    return '\r # Not available\r'
                if recent:
                    return self._flood_text(cfg)
            if cfg['flood_per_day']:
                today = db.gb_count(call, now - timedelta(days=1))
                if today is None:
                    return '\r # Not available\r'
                if today >= cfg['flood_per_day']:
                    return self._flood_text(cfg)
            entry_id = db.gb_add(call, text, now, cfg['keep'])
        except Exception as ex:
            self._db_error('add', ex)
            return '\r # Not available\r'
        if not entry_id:
            return '\r # Not available\r'
        return f'\r # Saved (nr {entry_id})\r'

    @staticmethod
    def _flood_text(cfg) -> str:
        parts = []
        if cfg['flood_interval_min']:
            parts.append(f"1 per {cfg['flood_interval_min']} min")
        if cfg['flood_per_day']:
            parts.append(f"{cfg['flood_per_day']} per day")
        return f"\r # Please wait ({', '.join(parts)})\r"

    # ---------------------------------------------------------------- GUEST
    def cmd_guest(self):
        cfg = guestbook_cfg()
        if not cfg['on']:
            return '\r # Guestbook is off\r'
        words = self._text_arg().split()
        if words and words[0].upper() == 'DEL':
            return self._delete(words[1:])
        if words and words[0].upper() in ('PIN', 'UNPIN'):
            return self._pin(words[1:], words[0].upper() == 'PIN')
        num = GB_LIST_DEFAULT
        if words:
            if not words[0].isdigit():
                return f'\r # GUEST [n]  (1..{GB_LIST_MAX})\r'
            num = min(GB_LIST_MAX, max(1, int(words[0])))
        db = self._db()
        if db is None:
            return '\r # Not available\r'
        try:
            # gb_list_ex (DB-52): the 5th field is the pin; an older database without it: none pinned
            list_ex = getattr(db, 'gb_list_ex', None)
            rows = [tuple(r) + (False,) * (5 - len(tuple(r)))
                    for r in (list_ex(num) if callable(list_ex) else db.gb_list(num)) or []]
            total = int(db.gb_total() or 0)
        except Exception as ex:
            self._db_error('list', ex)
            return '\r # Not available\r'
        if not rows:
            return '\r # The guestbook is empty\r'
        out = [f'=== Guestbook ({len(rows)} of {max(total, len(rows))}) ===']
        for entry_id, ts, call, text, pinned in (r[:5] for r in rows):
            out += self._entry_lines(entry_id, ts, call, text, pinned is True)
        return '\r' + '\r'.join(out) + '\r'

    @staticmethod
    def _entry_lines(entry_id, ts, call, text, pinned=False) -> list:
        if isinstance(ts, datetime):
            when = ts.strftime('%d.%m. %H:%M')
        else:
            when = str(ts or '')
            try:
                when = datetime.strptime(when[:19], '%Y-%m-%d %H:%M:%S').strftime('%d.%m. %H:%M')
            except ValueError:
                when = when[:12]
        mark = '*' if pinned else ' '
        head = f' {entry_id:>4}{mark}{when:<12} {str(call or "")[:9]:<9}'[:_HEAD_WIDTH].ljust(_HEAD_WIDTH)
        body = textwrap.wrap(clean_text(text), _LINE_WIDTH - _HEAD_WIDTH) or ['']
        return [head + body[0]] + [' ' * _HEAD_WIDTH + more for more in body[1:]]

    def _delete(self, words) -> str:
        if not getattr(self._cliMain, 'is_sysop_login', False) is True:
            return '\r # Sysop login (SYS) required\r'
        if len(words) != 1 or not words[0].isdigit():
            return '\r # GUEST DEL <nr>\r'
        db = self._db()
        if db is None:
            return '\r # Not available\r'
        try:
            # GUI-2-160 (R82): the same audit line as the GUI dialog (way cli, by, count, call - no text)
            from cli.guestbook_admin import delete_entries
            ok = bool(delete_entries(db, [int(words[0])], 'cli', self._to_call_str)[0])
        except Exception as ex:
            self._db_error('delete', ex)
            return '\r # Not available\r'
        if not ok:
            return '\r # No such entry\r'
        logger.info(f'CLI: guestbook entry {int(words[0])} deleted by {self._to_call_str}')
        self._audit('gb_delete', int(words[0]))
        return f'\r # Deleted (nr {int(words[0])})\r'

    def _pin(self, words, on: bool) -> str:
        """ GUEST PIN / UNPIN <nr> (BBS-277): sysop after SYS only, like DEL; gb_pin of DB-52 (False: no such entry,
            50 pinned already, a database without pins) """
        if not getattr(self._cliMain, 'is_sysop_login', False) is True:
            return '\r # Sysop login (SYS) required\r'
        name = 'PIN' if on else 'UNPIN'
        if len(words) != 1 or not words[0].isdigit():
            return f'\r # GUEST {name} <nr>\r'
        db = self._db()
        pin = getattr(db, 'gb_pin', None)
        if db is None or not callable(pin):
            return '\r # Not available\r'
        entry_id = int(words[0])
        try:
            ok = pin(entry_id, on) is True
        except Exception as ex:
            self._db_error('pin', ex)
            return '\r # Not available\r'
        if not ok:
            return '\r # Not possible (no such entry, or 50 kept already)\r' if on else '\r # No such entry\r'
        logger.info(f'CLI: guestbook entry {entry_id} {"pinned" if on else "unpinned"} by {self._to_call_str}')
        self._audit('gb_pin' if on else 'gb_unpin', entry_id)
        return f'\r # {"Kept" if on else "No longer kept"} (nr {entry_id})\r'

    def _audit(self, action: str, entry_id: int):
        """ one audit line per sysop change of the guestbook: number and call, never the text of the entry """
        try:
            from core.security import get_security
            get_security().audit('guestbook', action, call=self._base_call(), nr=int(entry_id))
        except Exception as ex:      # the change is done; a missing audit is logged, never breaks the CLI
            self._db_error('audit', ex)
