"""
Units: metric or imperial display (user decision 2026-12-19, package U1). Tk-free.

Everything is stored and computed metric inside PoPT (km, m, km/h, °C, mm, hPa).
Only display and input fields convert, with the unit system of the config:

    POPT_CFG.get_unit_cfg() -> {'unit_system': 'metric'|'imperial', 'wind_unit': ''|'km/h'|'mph'|'m/s'|'kn'}

Formatting (cfg=None: POPT_CFG; also accepted: 'metric'/'imperial', a unit cfg dict,
or an object with get_unit_cfg()):

    fmt_distance(12.345)            '12.3 km'   | '7.7 mi'     (< 1 km: '850 m' | < 0.1 mi: '420 ft')
    fmt_altitude(450)               '450 m'     | '1476 ft'
    fmt_speed(80)                   '80 km/h'   | '50 mph'
    fmt_wind(36)                    '36 km/h'   | '22 mph'     (or 'm/s'/'kn' by wind_unit)
    fmt_temperature(21.5)           '21.5 °C'   | '70.7 °F'
    fmt_rain(12.7)                  '12.7 mm'   | '0.50 in'
    fmt_pressure(1013.25)           '1013.2 hPa' | '29.92 inHg'
    None or a non-number gives ''.  Data sizes stay bytes (no unit system).

Values for tables/plots and input fields:

    distance_unit(cfg)              'km' | 'mi'      (column headers, labels)
    to_display_distance(km, cfg)    value in km or mi
    from_display_distance(v, cfg)   back to km (store this)
    same pairs for altitude (m/ft), speed (km/h/mph), temperature (°C/°F), rain (mm/in),
    pressure (hPa/inHg)

Plain conversions (no config): km_to_mi, mi_to_km, m_to_ft, ft_to_m, kmh_to_mph,
mph_to_kmh, kmh_to_ms, ms_to_kmh, kmh_to_kn, kn_to_kmh, c_to_f, f_to_c, mm_to_in,
in_to_mm, hpa_to_inhg, inhg_to_hpa.
"""
import math

METRIC = 'metric'
IMPERIAL = 'imperial'
UNIT_SYSTEMS = (METRIC, IMPERIAL)
WIND_UNITS = ('', 'km/h', 'mph', 'm/s', 'kn')      # '' = by unit system

# exact definitions
KM_PER_MI = 1.609344
M_PER_FT = 0.3048
MM_PER_IN = 25.4
HPA_PER_INHG = 33.8638866667
KMH_PER_KN = 1.852
KMH_PER_MS = 3.6


DATE_FMTS = ('de', 'iso', 'us')     # PRIO 184 (rest d): date format of the GUI only (fnc/date_fmt.py)


def getNew_unit_cfg() -> dict:
    return dict(
        unit_system=METRIC,
        wind_unit='',
        date_fmt='de',
    )


def normalize_unit_cfg(cfg) -> dict:
    result = getNew_unit_cfg()
    if isinstance(cfg, dict):
        system = str(cfg.get('unit_system', METRIC)).strip().lower()
        result['unit_system'] = system if system in UNIT_SYSTEMS else METRIC
        wind = str(cfg.get('wind_unit', '') or '').strip()
        result['wind_unit'] = wind if wind in WIND_UNITS else ''
        date = str(cfg.get('date_fmt', 'de') or 'de').strip().lower()
        result['date_fmt'] = date if date in DATE_FMTS else 'de'
    return result


# ---------------------------------------------------------------------------
# plain conversions

def km_to_mi(km):
    return km / KM_PER_MI


def mi_to_km(mi):
    return mi * KM_PER_MI


def m_to_ft(m):
    return m / M_PER_FT


def ft_to_m(ft):
    return ft * M_PER_FT


def kmh_to_mph(kmh):
    return kmh / KM_PER_MI


def mph_to_kmh(mph):
    return mph * KM_PER_MI


def kmh_to_ms(kmh):
    return kmh / KMH_PER_MS


def ms_to_kmh(ms):
    return ms * KMH_PER_MS


def kmh_to_kn(kmh):
    return kmh / KMH_PER_KN


def kn_to_kmh(kn):
    return kn * KMH_PER_KN


def c_to_f(c):
    return c * 9.0 / 5.0 + 32.0


def f_to_c(f):
    return (f - 32.0) * 5.0 / 9.0


def mm_to_in(mm):
    return mm / MM_PER_IN


def in_to_mm(inch):
    return inch * MM_PER_IN


def hpa_to_inhg(hpa):
    return hpa / HPA_PER_INHG


def inhg_to_hpa(inhg):
    return inhg * HPA_PER_INHG


# ---------------------------------------------------------------------------
# unit system of the config

def get_unit_cfg(cfg=None) -> dict:
    if cfg is None:
        from cfg.popt_config import POPT_CFG    # late: cfg/units.py must not need PoPT state
        cfg = POPT_CFG
    if isinstance(cfg, str):
        return normalize_unit_cfg({'unit_system': cfg})
    if isinstance(cfg, dict):
        return normalize_unit_cfg(cfg)
    getter = getattr(cfg, 'get_unit_cfg', None)
    if callable(getter):
        return normalize_unit_cfg(getter())
    return getNew_unit_cfg()


def get_unit_system(cfg=None) -> str:
    return get_unit_cfg(cfg)['unit_system']


def is_imperial(cfg=None) -> bool:
    return get_unit_system(cfg) == IMPERIAL


def _number(value):
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def _fmt(value, decimals: int, unit: str) -> str:
    text = '{:.{}f}'.format(value, max(0, int(decimals)))
    if text.startswith('-') and float(text) == 0:
        text = text[1:]                         # no '-0'
    return '{} {}'.format(text, unit)


# ---------------------------------------------------------------------------
# display units and values (for tables, plots and input fields)

def distance_unit(cfg=None) -> str:
    return 'mi' if is_imperial(cfg) else 'km'


def to_display_distance(km, cfg=None):
    return km_to_mi(km) if is_imperial(cfg) else km


def from_display_distance(value, cfg=None):
    return mi_to_km(value) if is_imperial(cfg) else value


def altitude_unit(cfg=None) -> str:
    return 'ft' if is_imperial(cfg) else 'm'


def to_display_altitude(m, cfg=None):
    return m_to_ft(m) if is_imperial(cfg) else m


def from_display_altitude(value, cfg=None):
    return ft_to_m(value) if is_imperial(cfg) else value


def speed_unit(cfg=None) -> str:
    return 'mph' if is_imperial(cfg) else 'km/h'


def to_display_speed(kmh, cfg=None):
    return kmh_to_mph(kmh) if is_imperial(cfg) else kmh


def from_display_speed(value, cfg=None):
    return mph_to_kmh(value) if is_imperial(cfg) else value


def wind_unit(cfg=None) -> str:
    unit_cfg = get_unit_cfg(cfg)
    if unit_cfg['wind_unit']:
        return unit_cfg['wind_unit']
    return 'mph' if unit_cfg['unit_system'] == IMPERIAL else 'km/h'


_WIND_TO = {'km/h': lambda v: v, 'mph': kmh_to_mph, 'm/s': kmh_to_ms, 'kn': kmh_to_kn}
_WIND_FROM = {'km/h': lambda v: v, 'mph': mph_to_kmh, 'm/s': ms_to_kmh, 'kn': kn_to_kmh}


def to_display_wind(kmh, cfg=None):
    return _WIND_TO[wind_unit(cfg)](kmh)


def from_display_wind(value, cfg=None):
    return _WIND_FROM[wind_unit(cfg)](value)


def temperature_unit(cfg=None) -> str:
    return '°F' if is_imperial(cfg) else '°C'


def to_display_temperature(c, cfg=None):
    return c_to_f(c) if is_imperial(cfg) else c


def from_display_temperature(value, cfg=None):
    return f_to_c(value) if is_imperial(cfg) else value


def rain_unit(cfg=None) -> str:
    return 'in' if is_imperial(cfg) else 'mm'


def to_display_rain(mm, cfg=None):
    return mm_to_in(mm) if is_imperial(cfg) else mm


def from_display_rain(value, cfg=None):
    return in_to_mm(value) if is_imperial(cfg) else value


def pressure_unit(cfg=None) -> str:
    return 'inHg' if is_imperial(cfg) else 'hPa'


def to_display_pressure(hpa, cfg=None):
    return hpa_to_inhg(hpa) if is_imperial(cfg) else hpa


def from_display_pressure(value, cfg=None):
    return inhg_to_hpa(value) if is_imperial(cfg) else value


# ---------------------------------------------------------------------------
# formatted text ('' for None / not a number)

def fmt_distance(km, cfg=None, decimals=None) -> str:
    """ km; short distances in m (< 1 km) or ft (< 0.1 mi) """
    km = _number(km)
    if km is None:
        return ''
    if is_imperial(cfg):
        mi = km_to_mi(km)
        if abs(mi) < 0.1:
            return _fmt(m_to_ft(km * 1000.0), 0, 'ft')
        value, unit = mi, 'mi'
    else:
        if abs(km) < 1.0:
            return _fmt(km * 1000.0, 0, 'm')
        value, unit = km, 'km'
    if decimals is None:
        decimals = 1 if abs(value) < 100 else 0
    return _fmt(value, decimals, unit)


def fmt_altitude(m, cfg=None, decimals=0) -> str:
    m = _number(m)
    if m is None:
        return ''
    return _fmt(to_display_altitude(m, cfg), decimals, altitude_unit(cfg))


def fmt_speed(kmh, cfg=None, decimals=0) -> str:
    kmh = _number(kmh)
    if kmh is None:
        return ''
    return _fmt(to_display_speed(kmh, cfg), decimals, speed_unit(cfg))


def fmt_wind(kmh, cfg=None, decimals=0) -> str:
    kmh = _number(kmh)
    if kmh is None:
        return ''
    return _fmt(to_display_wind(kmh, cfg), decimals, wind_unit(cfg))


def fmt_temperature(c, cfg=None, decimals=1) -> str:
    c = _number(c)
    if c is None:
        return ''
    return _fmt(to_display_temperature(c, cfg), decimals, temperature_unit(cfg))


def fmt_rain(mm, cfg=None, decimals=None) -> str:
    mm = _number(mm)
    if mm is None:
        return ''
    if decimals is None:
        decimals = 2 if is_imperial(cfg) else 1
    return _fmt(to_display_rain(mm, cfg), decimals, rain_unit(cfg))


def fmt_pressure(hpa, cfg=None, decimals=None) -> str:
    hpa = _number(hpa)
    if hpa is None:
        return ''
    if decimals is None:
        decimals = 2 if is_imperial(cfg) else 1
    return _fmt(to_display_pressure(hpa, cfg), decimals, pressure_unit(cfg))
