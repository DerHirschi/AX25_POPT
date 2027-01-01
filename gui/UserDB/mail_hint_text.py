"""
L8: the line "seen in mail (unconfirmed, date): software, features" of the User-DB window (Tk-free). The hint comes
from userdb.entry's mail_hint ({} or {sw, f, cs, a, ts}, checked again by UserDB.userdb_mail_hint.mail_hint_of);
the software text goes through safe_text and at most SW_MAX characters (SECURITY>USERDB-34).
"""
import math
import time
from collections.abc import Mapping

from cfg.log_helpers import safe_text
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

SW_MAX = 40
FEATURE_KEYS = {'7': 'udb_mail_hint_f_7', 'N': 'udb_mail_hint_f_n'}     # = bbs_mail_footer.FEATURES


def mail_hint_text(hint, tr) -> str:
    """ the grey line, '' without a hint (the window then shows nothing and takes no height) """
    if not isinstance(hint, Mapping) or not hint.get('sw'):
        return ''
    ts = hint.get('ts')
    ok = not isinstance(ts, bool) and isinstance(ts, (int, float)) and math.isfinite(ts) and ts > 0
    date = date_fmt.strftime('%d.%m.%Y', time.localtime(ts)) if ok else '?'
    parts = [safe_text(hint.get('sw'), SW_MAX)]
    parts += [tr(FEATURE_KEYS[ch]) for ch in str(hint.get('f') or '') if ch in FEATURE_KEYS]
    return tr('udb_mail_hint_line').format(date, ', '.join(parts))


def heard_text(heard, tr) -> str:
    """ PRIO 122 S4: field G (YYMMDD) as 'heard by a partner: DD.MM.YY', '' when none or not a date """
    g = str(heard or '')
    if len(g) != 6 or not g.isdigit() or not (1 <= int(g[2:4]) <= 12) or not (1 <= int(g[4:]) <= 31):
        return ''
    return tr('udb_heard_reported').format(f'{g[4:]}.{g[2:4]}.{g[:2]}')
