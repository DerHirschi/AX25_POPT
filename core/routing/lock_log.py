"""Lock log (NETROM-119, R50): every automatic and manual start and end of a lock, in one list.

Sources:
  check   route check: dead / locked, released, probation start and end, suspicion expired
  manual  sysop lock of a way dest via neighbour (config check.blocked)
  flap    flap damping of a link (NETROM-110)
  axip    AXIP address lock of links sharing one address (axip_share)

An entry is a plain dict (safe to hand to another thread, one JSON line in data/routing/locks_YYYY-MM.jsonl):
    t  time                 s  source (above)        d  destination ('' for link locks)
    l  link (neighbour)     p  port ('' if none)     o  old state     n  new state
    w  reason key (WHY)     a  reason arguments      x  English text of the original reason
The GUI shows the reason from rt_lockwhy_<w> in its language, the CLI the English WHY text; an unknown key
falls back to x. Nothing here carries an address or a secret.
"""
from __future__ import annotations
import time
from collections import deque

SRC_CHECK, SRC_MANUAL, SRC_FLAP, SRC_AXIP = 'check', 'manual', 'flap', 'axip'
SOURCES = (SRC_CHECK, SRC_MANUAL, SRC_FLAP, SRC_AXIP)
RING = 500                  # entries in memory (GUI, CLI), loaded from the files at start
MONTH_MAX = 5000            # entries written per month file; more are only counted

# reason key -> English text ({n}, {w}: arguments)
WHY = dict(
    fails_row='{n} automatic checks failed in a row',
    fails_window='{n} failures within the window',
    hard='NRR answer: no route',
    verify='verification failed',
    probation_failed='failed in probation',
    probe_failed='check before the end of the lock failed, locked again',
    lock_over='lock time over',
    announced='announced again',
    probe_ok='check before the end of the lock ok',
    ok_count='{n} checks ok',
    probation_passed='probation passed',
    expired='suspicion expired',
    effect_off='effect switched off',
    effect_on='effect switched on',
    sysop='by the sysop',
    flaps='{n} flaps within {w} min',
    flap_more='flap while damped',
    flap_calm='link calm again',
    flap_off='damping switched off',
    axip_lock='{n} anomalies, same AXIP address',
    axip_free='lock ended',
    other='',
)


def make_entry(src: str, dest: str, link: str, old: str, new: str, why: str, text: str = '', port='',
               now: float | None = None, **args) -> dict:
    return dict(t=round(time.time() if now is None else now, 1), s=src, d=dest or '', l=link or '',
                p='' if port in (None, '') else str(port), o=old, n=new, w=why if why in WHY else 'other',
                a={k: v for k, v in args.items() if v is not None}, x=str(text or ''))


def record(db, src: str, dest: str, link: str, old: str, new: str, why: str, text: str = '', port='', **args):
    """Add an entry over db.log_lock if this db has one (foreign fakes may not)."""
    log = getattr(db, 'log_lock', None)
    if callable(log):
        log(make_entry(src, dest, link, old, new, why, text, port, **args))


def why_text(entry: dict) -> str:
    """English reason of an entry (CLI)."""
    template = WHY.get(entry.get('w', ''), '')
    args = entry.get('a')
    try:
        text = template.format(**args) if template and isinstance(args, dict) else ''
    except (KeyError, IndexError, ValueError, TypeError):
        text = ''
    if not text and template and '{' not in template:
        text = template
    return text or str(entry.get('x', '') or '-')


class LockLog:
    """Ring of the last RING entries (worker writes, any thread reads a copy)."""

    def __init__(self, size: int = RING):
        self.ring = deque(maxlen=size)

    def add(self, entry: dict):
        self.ring.append(entry)

    def extend(self, entries):
        for entry in entries:
            self.ring.append(entry)

    def entries(self, num: int | None = None, dest: str = '', link: str = '') -> list:
        """newest first; dest/link filter (GUI: the selected way)"""
        for _ in range(3):
            try:
                items = list(self.ring)
                break
            except RuntimeError:            # changed by the worker meanwhile
                continue
        else:
            items = []
        if dest or link:
            items = [e for e in items if (not dest or e.get('d') == dest) and (not link or e.get('l') == link)]
        items.reverse()
        return items if num is None else items[:max(0, int(num))]


def fmt_line(entry: dict, why: str | None = None) -> str:
    """one line: time, destination, link (port), old -> new, reason"""
    link = str(entry.get('l', '')) + (f" p{entry['p']}" if entry.get('p') not in (None, '') else '')
    t = entry.get('t', 0)
    t = t if isinstance(t, (int, float)) and not isinstance(t, bool) else 0
    return (f"{time.strftime('%d.%m. %H:%M:%S', time.localtime(t))}  {entry.get('s', ''):<6} "
            f"{entry.get('d') or '-':<9} {link or '-':<12} {entry.get('o', '')}->{entry.get('n', '')}  "
            f"{why if why is not None else why_text(entry)}")
