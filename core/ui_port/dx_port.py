"""
S2 (Fern-GUI), DX mode in the main window (GUI>KOORDINATION-294 Q13, gui/guiMain/frames/side_global.py):

    snapshot dx_state   {'available', 'active', 'ports', 'by', 'left_s', 'tail_left_s', 'auto', 'auto_reasons',
                         'since', 'end', 'was_active'} (DxMode.status(); since/end/was_active epoch, 0 = none),
                        every 1 s
    command  dx.start(ports=[], max_min)  the DX mode on: the ports given, else those of the DX settings; max_min
                                          (0 = open, at most 1440) - left out: the DX settings' value
    command  dx.stop(reason='')   the DX mode off (reason for the log and the sysop message)
    command  dx.ack_hint          the hint 'DX mode was on when PoPT ended' (was_active) seen

Operator, local only (S3: Security). The settings: dx.set_cfg (settings_port.py). Tk-free (Python >= 3.8).
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import snapshot

DX_REFRESH_S = 1.0
OFF = {'available': False, 'active': False, 'ports': [], 'by': '', 'left_s': 0, 'tail_left_s': 0, 'auto': False,
       'auto_reasons': [], 'since': 0.0, 'end': 0.0, 'was_active': 0.0}
MAX_MIN = 1440
REASON_MAX = 80


def _dx(core):
    from automation.dx_mode_view import get_dx
    return get_dx(core)


@snapshot('dx_state', role='operator', refresh_s=DX_REFRESH_S, local_only=True)
def _dx_state(core):
    """ the DX mode: available, active, ports, started by, seconds left (also of the tail after a DX alarm),
        automatic start on a DX alarm and its reasons """
    dx = _dx(core)
    if dx is None:
        return dict(OFF)
    st = dx.status()
    clock = getattr(dx, '_clock', None)
    tail = st.get('tail_until') or 0
    tail_left = max(0, int(tail - clock())) if tail and callable(clock) else 0
    ports = [int(p) for p in st.get('ports') or []]
    # GUI>KOORDINATION-302 (7), GUI-2>CORE-5 (2): the mode's clock is time.time - since/end as epoch;
    # end: the earlier of the maximum time and the tail after a DX alarm, 0 = open
    ends = [float(t) for t in (st.get('until'), tail) if isinstance(t, (int, float)) and t > 0]
    return {'available': True, 'active': bool(ports), 'ports': ports, 'by': str(st.get('by') or ''),
            'left_s': int(st.get('left_s') or 0), 'tail_left_s': tail_left, 'auto': bool(st.get('auto')),
            'auto_reasons': [str(r) for r in st.get('auto_reasons') or []],
            'since': _epoch(st.get('since')) if ports else 0.0, 'end': min(ends) if ports and ends else 0.0,
            'was_active': _epoch(getattr(dx, 'was_active', 0))}


def _epoch(value) -> float:
    return float(value) if type(value) in (int, float) and value > 0 else 0.0


@command('dx.start', role='operator', local_only=True, args={'ports': (list, []), 'max_min': (int, None)})
def _dx_start(core, ports, max_min):
    """ the DX mode on, for the ports given (else those of the DX settings or of the DX alarm); max_min: the
        maximum time in minutes (0 = open), left out: that of the DX settings """
    if not all(type(p) is int for p in ports):
        raise ValueError('ports: port ids')
    if max_min is not None and not 0 <= max_min <= MAX_MIN:
        raise ValueError(f'max_min: 0..{MAX_MIN}')
    dx = _dx(core)
    if dx is None:
        raise JobFailed('no DX mode')
    if not dx.start(ports=list(ports) or None, by='hand', max_min=max_min):
        raise JobFailed('DX mode not started (no radio port)')
    _dirty(core)


@command('dx.stop', role='operator', local_only=True, args={'reason': (str, '')}, key='')
def _dx_stop(core, reason):
    """ the DX mode off; reason (one line) goes into the log and the sysop message """
    reason = ' '.join(''.join(c if c.isprintable() else ' ' for c in reason).split())[:REASON_MAX]
    dx = _dx(core)
    if dx is None:
        raise JobFailed('no DX mode')
    if not dx.stop(by='hand', reason=reason):
        raise JobFailed('DX mode was not on')
    _dirty(core)


@command('dx.ack_hint', role='operator', local_only=True, args={})
def _dx_ack_hint(core):
    """ the hint 'DX mode was on when PoPT ended' seen (DxMode.ack_was_active) """
    dx = _dx(core)
    if dx is None:
        raise JobFailed('no DX mode')
    dx.ack_was_active()
    _dirty(core)


def _dirty(core):
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is not None:
        snaps.mark_dirty('dx_state')
