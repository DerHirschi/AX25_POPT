"""
PRIO 86: what a write action of the message center asks of DEV-BBS' write facade (BbsCenterWrite), Tk-free.
write_plan() turns (action, folder, selected rows) into the calls; the window runs them in its helper thread and
greys a button whose method the facade does not have (yet). Every call returns (ok, error text) (BBS>GUI-63).
Delivered by DEV-BBS: set_flag(bid, mark, on) with mark I (important) or A (archive), set_new(bid, on),
save_draft(row), save_template(row), delete(folder, keys) (at most DELETE_MAX a call), restore(keys) (incoming
only), release(bids), dequeue(fwd_ids), send_now(partner) (BBS>GUI-64). hold(bids) does not exist (BBSHold has
no hold by hand): that button stays grey.
"""
from typing import List, Tuple

from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm

MARK_IMPORTANT, MARK_ARCHIVE = 'I', 'A'
# action -> the facade method it needs (a button is grey while the facade lacks it)
METHOD = {
    fm.A_STAR: 'set_flag', fm.A_ARCHIVE: 'set_flag', fm.A_UNREAD: 'set_new',
    fm.A_DELETE: 'delete', fm.A_RESTORE: 'restore',
    fm.A_HOLD: 'hold', fm.A_RELEASE: 'release', fm.A_DEQUEUE: 'dequeue', fm.A_SEND_NOW: 'send_now',
    fm.A_REROUTE: 'reroute',        # R50 stage B: through its dialog (gui/msgcenter/reroute_win), no plan here
}
# deleting and taking out of the queue cannot be undone from the center: always ask (N5); a hold mail deleted is
# discarded (the hold facade's 'discard')
ASK_FIRST = frozenset((fm.A_DELETE, fm.A_DEQUEUE))
DELETE_MAX = 50                 # the facade takes at most so many keys a call


def can(writer, action: str) -> bool:
    name = METHOD.get(action)
    return bool(name) and callable(getattr(writer, name, None))


def write_plan(action: str, item_id: str, rows: List[dict]) -> List[Tuple[str, tuple]]:
    """ [(method, args)] for the selected rows; [] when there is nothing to do. Toggles go by the first row:
        star all when the first is not starred, else unstar all (as mail programs do). """
    folder = fm.folder_of(item_id)
    rows = [r for r in rows or [] if r]
    if not rows or action not in METHOD:
        return []
    bids = [r['bid'] for r in rows if r.get('bid')]
    if action == fm.A_STAR:
        on = not rows[0].get('important')
        return [('set_flag', (bid, MARK_IMPORTANT, on)) for bid in bids]
    if action == fm.A_ARCHIVE:
        return [('set_flag', (bid, MARK_ARCHIVE, True)) for bid in bids]
    if action == fm.A_UNREAD:
        on = not rows[0].get('new')
        return [('set_new', (bid, on)) for bid in bids]
    if action == fm.A_DELETE:
        keys = [k for k in (dm.key_of(folder, r) for r in rows) if k not in (None, '', (None, ''))]
        return [('delete', (folder, keys[i:i + DELETE_MAX])) for i in range(0, len(keys), DELETE_MAX)]
    if action == fm.A_RESTORE:
        # only incoming mails come back; a sent one deleted has no way back (the facade says no)
        keys = [dm.key_of(folder, r) for r in rows if r.get('mid') is not None and r.get('tag') == 'IN']
        return [('restore', (keys,))] if keys else []
    if action in (fm.A_HOLD, fm.A_RELEASE):
        return [(METHOD[action], (bids,))] if bids else []
    if action == fm.A_DEQUEUE:
        ids = [r['fwd_id'] for r in rows if r.get('fwd_id') is not None]
        return [('dequeue', (ids,))] if ids else []
    if action == fm.A_SEND_NOW:
        partner = rows[0].get('partner') or (item_id[len(fm.PARTNER_PREFIX):]
                                             if item_id.startswith(fm.PARTNER_PREFIX) else '')
        return [('send_now', (partner,))] if partner else []
    return []


def run_plan(writer, plan: List[Tuple[str, tuple]]) -> Tuple[bool, str]:
    """ helper thread: run the calls; (all ok, the first error text) """
    first_err = ''
    all_ok = True
    for name, args in plan:
        res = getattr(writer, name)(*args)
        ok, err = res if isinstance(res, tuple) and len(res) == 2 else (bool(res), '')
        if not ok:
            all_ok = False
            first_err = first_err or str(err or '')
    return all_ok, first_err
