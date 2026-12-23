"""
System-Web stage B2: release held BBS mails (KOORDINATION R43 F3: admin only, with a question and audit, off by
default through web.sys.sys_actions). Runs through the ActionGate of web/sys_actions.py like every action (one rate
budget with the BBS sysop area, SECURITY>WEB-34 1).

POST /api/act/bbs_hold_release   {"target": ["BID", ...], "fp": "<fp of row 1>,<fp of row 2>,..."}
     -> {"ok": true, "released": [...], "skipped": n}

- target: 1..HOLD_BATCH_MAX distinct BIDs (prop_bid_ok of DEV-BBS: at most 12, printable, no space). A bulk
  release is one call (SECURITY>WEB-34 1); anything else is 400.
- fp: the fp of each row of GET /api/bbs/hold (one page, LIST_MAX rows of DEV-BBS: the page offers only the rows
  it shows, so a BID beyond that page cannot be chosen; sent anyway it gives 409 - fail closed, SECURITY>WEB-35 2) (DEV-BBS bbs_web_sysop.fp over the visible fields), joined with ','
  in the order of target. The gate reads the hold list again: a mail released, discarded or changed meanwhile
  (or not in the list any more) gives 409 and nothing is released.
- sudo: a released mail goes into the forward and so on air - the password at most SUDO_WINDOW old.
- run: SysFacade.bbs_hold_release -> BBSHold.apply(..., 'release', call, 'WEB'); the DB writes pms_hold_log
  itself. A mail another sysop released between check and run is left out ('skipped'), never an error.
"""
from bbs.bbs_charset import prop_bid_ok
from web.sys_actions import Action

HOLD_BATCH_MAX = 50
NAME_HOLD_RELEASE = 'bbs_hold_release'


def _clean_bids(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= HOLD_BATCH_MAX:
        return None
    out = []
    for bid in raw:
        if not isinstance(bid, str) or not prop_bid_ok(bid) or bid in out:
            return None
        out.append(bid)
    return tuple(out)


def hold_release_action(facade) -> Action:
    def held_fps():
        data = facade.bbs('hold', {})
        items = data.get('items') if isinstance(data, dict) else None
        if not isinstance(items, list):
            return None
        return {row.get('bid'): row.get('fp') for row in items if isinstance(row, dict)}

    def fp(target):
        now = held_fps()
        if now is None:
            return None                         # BBS not available: 409, nothing happens
        fps = [now.get(bid) for bid in target]
        if not all(isinstance(one, str) and one for one in fps):
            return None
        return ','.join(fps)

    def run(target, ctx):
        released = facade.bbs_hold_release(target, ctx['user'])
        released = [bid for bid in released if bid in target]
        return {'released': released, 'skipped': len(target) - len(released)}

    return Action(NAME_HOLD_RELEASE, 'admin', run, _clean_bids, fp, sudo=True,
                  show=lambda target: 'n=%d: %s' % (len(target), ' '.join(target)))   # the count first (WEB-35 1)


def register(registry, facade):
    registry.register(hold_release_action(facade))
