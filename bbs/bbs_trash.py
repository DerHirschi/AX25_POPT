"""
R43 (BBS sysop web B3, decision F2; KOORDINATION ok): incoming mails to the trash and back, with a log.

Only moves: trash sets 'DL' and keeps the row, untrash puts the flag from before back - only for a mail this way
put into the trash (last log entry 'trash'). Nothing here deletes for good. Held mails ('H') are left out, they
have their own actions (bbs_hold). The log is pms_hold_log (no schema change), so the hold log shows these entries
too (action 'trash' / 'untrash', reason = flag before / after).
DB calls: not from the port/RX thread (like BBSHold).
"""
from bbs.bbs_charset import display_addr
from cfg.logger_config import logger

ACT_TRASH = 'trash'
ACT_UNTRASH = 'untrash'
ACTIONS = (ACT_TRASH, ACT_UNTRASH)

VIA_BOX, VIA_NODE, VIA_GUI, VIA_WEB = 'BOX', 'NODE', 'GUI', 'WEB'
VIAS = (VIA_BOX, VIA_NODE, VIA_GUI, VIA_WEB)

APPLY_MAX = 50              # BIDs of one call; more is refused as a whole (WEB>BBS-13)
BY_MAX = 12                 # pms_hold_log.by_call
_LOG_TAG = 'BBS-Trash: '


class BBSMailTrash:
    def __init__(self, get_db):
        self._get_db = get_db

    def apply(self, bids, action: str, by_call: str, via: str) -> list:
        """ trash / untrash the given BIDs; returns the BIDs really changed (one another sysop moved in the
            meantime is left out). ValueError: unknown action or way, more than APPLY_MAX BIDs. """
        if action not in ACTIONS:
            raise ValueError(f'unknown trash action {action!r}')
        if via not in VIAS:
            raise ValueError(f'unknown trash way {via!r}')
        bids = [str(b) for b in dict.fromkeys(bids or []) if b]
        if len(bids) > APPLY_MAX:
            raise ValueError(f'too many BIDs ({len(bids)} > {APPLY_MAX})')
        if not bids:
            return []
        by_call = display_addr(by_call)[:BY_MAX] or '?'
        changed = list(self._get_db().bbs_trash_apply(bids, action, by_call, via) or [])
        if changed:
            logger.info(_LOG_TAG + f"{action} by {by_call} via {via}: {', '.join(changed)}")
        return changed
