"""
System-Web stage B: actions of the BBS sysop area (KOORDINATION R43, each with its own release; admin only, with a
question and audit, off by default through web.sys.sys_actions). They run through the ActionGate of
web/sys_actions.py like every action (one rate budget with the BBS sysop area, SECURITY>WEB-34 1). The roles match
the ROLES table of DEV-BBS (bbs/bbs_web_sysop.py, test).

B2 POST /api/act/bbs_hold_release  {"target": ["BID", ...], "fp": "<fp of row 1>,<fp of row 2>,..."}
     -> {"ok": true, "released": [...], "skipped": n}
- target: 1..HOLD_BATCH_MAX distinct BIDs (prop_bid_ok of DEV-BBS: at most 12, printable, no space). A bulk
  action is one call (SECURITY>WEB-34 1); anything else is 400.
- fp: the fp of each row of GET /api/bbs/hold (one page, LIST_MAX rows of DEV-BBS: the page offers only the rows
  it shows, so a BID beyond that page cannot be chosen; sent anyway it gives 409 - fail closed, SECURITY>WEB-35 2),
  joined with ',' in the order of target. The gate reads the list again: a mail released, discarded or changed
  meanwhile (or not in the list any more) gives 409 and nothing happens.
- sudo: a released mail goes into the forward and so on air - the password at most SUDO_WINDOW old.
- run: SysFacade.bbs_hold_release -> BBSHold.apply(..., 'release', call, 'WEB'); the DB writes pms_hold_log
  itself. A mail another sysop released between check and run is left out ('skipped'), never an error.

B3 POST /api/act/bbs_mail_trash  {"target": {"typ": "P"|"B", "before": mid|null, "bids": [...]}, "fp": "..."}
     -> {"ok": true, "trashed": [...], "skipped": n}
- only to the trash (flag DL, the row stays, the old flag in the log) - never a final delete (F2). Back from the
  trash is not a web action (not released).
- typ and before name the page of GET /api/bbs/mail the rows come from; the gate reads that page again for fp.
- no sudo: nothing goes on air and the mail stays in the DB. Held mails are left out by DEV-BBS (they go through
  hold), as is a mail already in the trash ('skipped').
- run: SysFacade.bbs_mail_trash -> BBSMailTrash.apply(..., 'trash', call, 'WEB') of DEV-BBS, log in pms_hold_log.
"""
from bbs.bbs_charset import prop_bid_ok
from web.sys_actions import Action

HOLD_BATCH_MAX = 50
NAME_HOLD_RELEASE = 'bbs_hold_release'
NAME_MAIL_TRASH = 'bbs_mail_trash'
MID_MAX = 10 ** 12          # like the mail query of GET /api/bbs/mail (api_sys._bbs_args)


def _clean_bids(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= HOLD_BATCH_MAX:
        return None
    out = []
    for bid in raw:
        if not isinstance(bid, str) or not prop_bid_ok(bid) or bid in out:
            return None
        out.append(bid)
    return tuple(out)


def _fps_of(data):
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    return {row.get('bid'): row.get('fp') for row in items if isinstance(row, dict)}


def _joined(now, bids):
    """ the fps of bids in order, joined; None if the list is not there or a BID has no fp in it """
    if now is None:
        return None                             # BBS not available: 409, nothing happens
    fps = [now.get(bid) for bid in bids]
    if not all(isinstance(one, str) and one for one in fps):
        return None
    return ','.join(fps)


def _show(bids) -> str:
    return 'n=%d: %s' % (len(bids), ' '.join(bids))      # the count first: the audit cuts the text (WEB-35 1)


def hold_release_action(facade) -> Action:
    def held_fps():
        return _fps_of(facade.bbs('hold', {}))

    def fp(target):
        return _joined(held_fps(), target)

    def run(target, ctx):
        released = facade.bbs_hold_release(target, ctx['user'])
        released = [bid for bid in released if bid in target]
        return {'released': released, 'skipped': len(target) - len(released)}

    return Action(NAME_HOLD_RELEASE, 'admin', run, _clean_bids, fp, sudo=True,
                  show=_show)


def _clean_page(raw):
    """ {typ, before, bids} -> (typ, before, bids) or None """
    if not isinstance(raw, dict) or set(raw) - {'typ', 'before', 'bids'}:
        return None
    typ, before = raw.get('typ'), raw.get('before')
    if typ not in ('P', 'B'):
        return None
    if before is not None and (isinstance(before, bool) or not isinstance(before, int) or not 0 < before < MID_MAX):
        return None
    bids = _clean_bids(raw.get('bids'))
    return None if bids is None else (typ, before, bids)


def mail_trash_action(facade) -> Action:
    def fp(target):
        typ, before, bids = target
        args = {'typ': typ} if before is None else {'typ': typ, 'before': before}
        return _joined(_fps_of(facade.bbs('mail', args)), bids)

    def run(target, ctx):
        bids = target[2]
        trashed = [bid for bid in facade.bbs_mail_trash(bids, ctx['user']) if bid in bids]
        return {'trashed': trashed, 'skipped': len(bids) - len(trashed)}

    return Action(NAME_MAIL_TRASH, 'admin', run, _clean_page, fp,
                  show=lambda target: target[0] + ' ' + _show(target[2]))


def register(registry, facade):
    registry.register(hold_release_action(facade))      # B2 (R43 F3)
    registry.register(mail_trash_action(facade))        # B3 (R43 F2)
