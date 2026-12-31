"""
GCV-28 (KOORDINATION>GUI-329): a settings page open while the core's config of its areas changes (by the core,
another GUI or a remote GUI) no longer shows the old values silently.

The settings window takes the versions of a page's areas when the page is built (the config mirror: locally the
core's own counters, remotely the core's versions the copy got with cfg_changed) and looks again once a second:

- a page without input (has_changes() False) is built again on the new values at once (its view comes back);
- a page with input, or one that cannot tell (no has_changes, or it failed): nothing is overwritten - the window
  says 'changed in the core - reload?' with a button; the button builds the page again (the input goes).

An own save is no foreign change: the versions are taken again when the core took it (the window's on_done).
Locally the writer counted them already then; a remote copy hears its own write a little later (cfg_changed), so
there the next version step of an area it wrote within OWN_GRACE_S is the own one (one step, then watched again).
A page that is covered for its unread areas (GCV-20/23) is left to that round. Tk-free but the window object.
"""
import time

from gui.settings.remote_pages import REMOTE_PAGES

ROUND_MS = 1000             # how often the window looks at the versions (one int per area)
OWN_GRACE_S = 5.0           # after an own save: a new version of the areas it wrote is the own one

UNKNOWN = object()          # has_changes could not tell


def areas_of(name: str) -> tuple:
    page = REMOTE_PAGES.get(name)
    if page is None or page.kind == 'gui':
        return ()
    return tuple(sorted(page.areas))


def versions(mirror, areas) -> dict:
    """ {area: version} of the areas the mirror knows a version of """
    out = {}
    get = getattr(mirror, 'version', None)
    if not callable(get):
        return out
    for area in areas:
        try:
            version = get(area)
        except Exception:           # a mirror that cannot tell: the area is not watched (as before GCV-28)
            continue
        if version is not None:
            out[area] = version
    return out


def changed_areas(taken: dict, now: dict) -> list:
    """ the areas whose version differs from the one taken at the build (an area not known then is not counted) """
    return sorted(a for a, v in taken.items() if a in now and now[a] != v)


def page_input(page):
    """ True / False: the page has unsaved input; UNKNOWN: it cannot tell (then nothing is overwritten) """
    check = getattr(page, 'has_changes', None)
    if not callable(check):
        return UNKNOWN
    try:
        return bool(check())
    except Exception:               # cannot tell: losing input is worse than a note
        return UNKNOWN


class Watch:
    """ the versions per built page of one settings window """

    def __init__(self, clock=time.monotonic):
        self.taken = {}             # page name -> {area: version} at its build (or its last reload)
        self.stale = {}             # page name -> areas changed in the core while the page holds input
        self._own = {}              # area -> monotonic time until which its new version is the own save's
        self._clock = clock

    def take(self, name: str, mirror):
        areas = areas_of(name)
        if areas:
            self.taken[name] = versions(mirror, areas)
        self.stale.pop(name, None)

    def forget(self, name: str):
        self.taken.pop(name, None)
        self.stale.pop(name, None)

    def saved(self, areas, mirror):
        """ the window's own save went to the core: its versions are the window's """
        if getattr(mirror, 'remote', False) is True:
            until = self._clock() + OWN_GRACE_S
            for area in areas:
                self._own[area] = until
        for name in list(self.taken):
            self.take(name, mirror)

    def look(self, mirror, skip=()) -> dict:
        """ -> {page name: changed areas} of the built pages (the own save's areas taken again) """
        now_t = self._clock()
        self._own = {a: t for a, t in self._own.items() if t > now_t}
        out = {}
        for name, taken in list(self.taken.items()):
            if name in skip:
                continue
            now = versions(mirror, taken)
            changed = changed_areas(taken, now)
            own = [a for a in changed if a in self._own]
            for area in own:
                taken[area] = now[area]
                self._own.pop(area, None)       # one step: a later change is a change again
            changed = [a for a in changed if a not in own]
            if changed:
                out[name] = changed
        return out
