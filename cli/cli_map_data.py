"""
P159 (KOORDINATION>WEB-48/49): data part of the CLI command MAP - pure functions, no I/O, no GUI, Python 3.8.

Sketch: DEV-Web/entwurf/SKIZZE_P159_STATIONSINFO.md (sections 5 and 6 read by DEV-Security).

Rules that this module holds:
  * Fail closed: an access is shown to other users only when the sysop set it 'public' in station_info. A missing
    entry, an unknown key or anything unreadable means 'home network only'.
  * Never an address from the configuration (bind address, parm_PortParm, axip_add, peer axip): the only address
    MAP prints is the text the sysop typed into station_info 'addr', and only in the form public_addr() gives.
  * Foreign text (QTH and locator from the UserDB, port names, calls) goes through safe_text(): 7-bit ASCII,
    no control characters, cut to its column.
"""
import time

from cli.cli_status_fmt import ascii_only
from cfg.station_info_cfg import (ACCESS_LABELS, LAN_NAME_ENDS, access_label, accesses,  # noqa: F401  (MAP's names)
                                  public_addr)
from fnc import pub_addr
from fnc.loc_fnc import compass_point, is_valid_locator, locator_bearing, locator_distance
from fnc.str_fnc import convert_umlaute_to_ascii

ADDR_MAX = pub_addr.MAX_LEN         # characters of a sysop address text
BRAKE_S = 10.0                      # F2: at most one MAP per connection in this many seconds

# the accesses (keys, labels, order, which are configured) live in cfg/station_info_cfg: the settings dialog uses
# them too

# ---------------------------------------------------------------------------
# text

def safe_text(text, width: int = 0) -> str:
    """ foreign text for one column: umlauts written out, every other non-printable or non-ASCII character '?',
    blanks squeezed, cut to width (0 = no cut). ESC and other control characters never pass. """
    if text is None:
        return ''
    try:
        text = convert_umlaute_to_ascii(str(text))
    except Exception:       # noqa: BLE001 - fail closed: unreadable text is no text
        return ''
    text = ' '.join(ascii_only(text).split())
    return text[:width] if width > 0 else text


# ---------------------------------------------------------------------------
# the sysop's public address text

def addr_ok(text) -> bool:
    return bool(public_addr(text))


# ---------------------------------------------------------------------------
# accesses

def public_of(station_info, key: str):
    """ (public, addr) of one access from the station_info config; (False, '') for anything not readable """
    try:
        entry = ((station_info or {}).get('access') or {}).get(key)
        if not isinstance(entry, dict) or entry.get('public') is not True:
            return False, ''
        addr = entry.get('addr', '')
        return True, addr if isinstance(addr, str) else ''
    except Exception:       # noqa: BLE001 - fail closed
        return False, ''


def access_rows(rows, station_info, sysop: bool) -> list:
    """ rows of accesses() -> [{key, label, on, public, addr}] for the output. Other users only get public
    accesses that are on; the sysop gets all. addr is the public_addr() form of the text, '' if it fails. """
    out = []
    for key, on in rows:
        public, addr = public_of(station_info, key)
        if not sysop and not (public and on):
            continue
        out.append(dict(key=key, label=access_label(key), on=bool(on), public=public,
                        addr=public_addr(addr) if public else ''))
    return out


# ---------------------------------------------------------------------------
# link partners and forward partners

def peer_rows(peers, sysop: bool) -> list:
    """ peer snapshots (Peer.snapshot() dicts) -> [{call, typ, quality, port_id, state, hidden}]. Other users
    never see hidden or disabled peers. Address and info fields of the snapshot are not taken. """
    out = []
    for peer in peers or ():
        if not isinstance(peer, dict):
            continue
        hidden = bool(peer.get('hidden'))
        enabled = peer.get('enabled', True) is not False
        if not sysop and (hidden or not enabled):
            continue
        out.append(dict(call=safe_text(peer.get('call'), 10), typ=safe_text(peer.get('soll_typ') or peer.get('typ'), 2),
                        quality=peer.get('quality') if isinstance(peer.get('quality'), int) else None,
                        port_id=peer.get('port_id'), state=safe_text(peer.get('link_state'), 10),
                        hidden=hidden, enabled=enabled))
    return sorted(out, key=lambda row: row['call'])


def distance_km(own_loc, loc):
    """ km between two valid locators, None otherwise (locator_distance() alone takes a bad locator as 0/0) """
    try:
        if not (is_valid_locator(own_loc) and is_valid_locator(loc)):
            return None
        return float(locator_distance(own_loc, loc))
    except Exception:   # noqa: BLE001 - a bad locator gives no distance
        return None


def fwd_rows(calls, fwd_cfgs, own_loc, lookup, info=None, sysop: bool = False) -> list:
    """ forward partners -> [{call, loc, qth, km, dir, port_id, fail}]. lookup(call) -> (locator, qth) from
    the UserDB; distance and bearing from own_loc. fail (since when the partner fails) only for the sysop. The
    axip_add of the forward config is never taken. """
    out = []
    for call in calls or ():
        try:
            loc, qth = lookup(call)
        except Exception:   # noqa: BLE001 - an unreadable entry is shown without location
            loc, qth = '', ''
        loc = safe_text(loc, 10).upper()
        cfg = (fwd_cfgs or {}).get(call) if isinstance(fwd_cfgs, dict) else None
        km = distance_km(own_loc, loc)
        partner = (info or {}).get(call) if isinstance(info, dict) else None
        out.append(dict(call=safe_text(call, 10), loc=loc, qth=safe_text(qth, 18), km=km,
                        dir=compass_point(locator_bearing(own_loc, loc)) if loc else '',
                        port_id=cfg.get('port_id') if isinstance(cfg, dict) else None,
                        fail=(partner or {}).get('fail_since') if sysop and isinstance(partner, dict) else None))
    return out


# ---------------------------------------------------------------------------
# brake

class MapBrake:
    """ F2: one MAP per connection in BRAKE_S seconds. allow() is True for the first call and again once the
    time is over; a refused call does not move the window. """
    __slots__ = ('_last', '_clock')

    def __init__(self, clock=time.monotonic):
        self._last = None
        self._clock = clock

    def allow(self) -> bool:
        now = self._clock()
        if self._last is not None and 0 <= now - self._last < BRAKE_S:
            return False
        self._last = now
        return True

    def wait_s(self) -> int:
        """ whole seconds until the next MAP is allowed (0 = now) """
        if self._last is None:
            return 0
        left = BRAKE_S - (self._clock() - self._last)
        return max(0, int(left + 0.999))
