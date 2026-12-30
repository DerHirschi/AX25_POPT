"""
PRIO 101 (SKIZZE_PRIO101.md 1.2): how an edge and a station of the network picture look - the layer shows in the
line AND the colour (colour alone is not enough: colour blindness, dark themes), the certainty in the strength,
the brightness and the mark "?". One table for the Lagebild, the NET/ROM frame, the FWD frame, the map and
Pacman (which takes only colours and dash patterns from here).

    edge_style(layer, cert, n=1) -> EdgeStyle(dash, double, colour, width, mark, tip_key)
    station_shape(typ, unproven=False) -> (shape, hollow)
    LEGEND                         [(layer or cert, string key)] for the legend overlay

Colours: fixed hex values that read on light and dark themes; 'theme_up' is the up colour of the active theme
(gui.gui_classes.state_colors), resolved by the canvas. Tk-free, Python >= 3.8.
"""
from collections import namedtuple

EdgeStyle = namedtuple('EdgeStyle', 'dash double colour width mark tip_key')

LAYERS = ('ax25', 'netrom_link', 'netrom_route', 'onward', 'bbs', 'rep')
CERTS = ('proven', 'reported', 'uncertain')

# layer -> (dash pattern, double line, colour); () = solid
_LAYER = {
    'ax25': ((), False, 'theme_up'),
    'netrom_link': ((), True, '#3a7bd5'),
    'netrom_route': ((1, 3), False, '#7f93b0'),
    'onward': ((6, 4), False, '#8c8c8c'),
    'bbs': ((8, 3, 2, 3), False, '#9b59b6'),
    'rep': ((2, 4), False, '#c77c1e'),      # NETX 3.5.1: what other boxes reported, dotted amber, off by default
}
UNCERTAIN_DASH = (4, 4)
UNCERTAIN_COLOUR = '#8c8c8c'
# reported: the same line, lighter - mixed half with this
LIGHTER = 0.45

DEFAULT_LAYERS = frozenset(('ax25', 'onward'))     # NET/ROM off by default, only for comparison (spec 1.4); bbs: FWD frame


def _lighter(colour: str) -> str:
    if not colour.startswith('#') or len(colour) != 7:
        return colour               # a theme role: the canvas lightens it
    rgb = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    return '#' + ''.join(f'{int(c + (255 - c) * LIGHTER):02x}' for c in rgb)


def width_of(n) -> int:
    """ line strength by how often it was seen: 1, 2 or 3 px """
    try:
        n = int(n)
    except (TypeError, ValueError):
        return 1
    return 1 if n < 5 else 2 if n < 50 else 3


def edge_style(layer: str, cert: str, n=1) -> EdgeStyle:
    dash, double, colour = _LAYER.get(layer, _LAYER['onward'])
    width = width_of(n)
    if cert == 'uncertain':
        return EdgeStyle(dash or UNCERTAIN_DASH, double, UNCERTAIN_COLOUR, 1, '?', 'nm_tip_uncertain')
    if cert == 'reported':
        return EdgeStyle(dash, double, _lighter(colour), width, '', 'nm_tip_reported')
    return EdgeStyle(dash, double, colour, width, '', 'nm_tip_proven')


_SHAPES = {'own': 'double_circle', 'node': 'square', 'digi': 'diamond', 'bbs': 'pentagon'}


def station_shape(typ: str, unproven: bool = False) -> tuple:
    """ (shape, hollow); a call that is only claimed (call_unproven) is drawn hollow """
    return _SHAPES.get(typ, 'circle'), bool(unproven)


def label_shade(age_s) -> str:
    """ 'full' (up to 1 h), 'normal' (up to 24 h), 'grey' (older or unknown) """
    try:
        age = float(age_s)
    except (TypeError, ValueError):
        return 'grey'
    return 'full' if age <= 3600 else 'normal' if age <= 86400 else 'grey'


LEGEND = (
    ('ax25', 'nm_leg_ax25'), ('netrom_link', 'nm_leg_netrom_link'), ('netrom_route', 'nm_leg_netrom_route'),
    ('onward', 'nm_leg_onward'), ('bbs', 'nm_leg_bbs'), ('rep', 'nm_leg_rep'),
    ('proven', 'nm_leg_proven'), ('reported', 'nm_leg_reported'), ('uncertain', 'nm_leg_uncertain'),
)
