"""
PRIO 99 (DW_EMPFANGSGUETE 7, KOORDINATION): reception quality of a station in the station view - Tk-free.

The record of userdb.peer_params (UserDB/peer_params_model, DEV-AX25) keeps the reception samples rx_level (audio
level 0-999) and rx_fec (0 AX.25, 1 FX.25) as [value, weight, ts, link]. From them:
- summary_of(rec): the shape of the ext.rx_quality summary (DEV-Direwolf), so the texts come from the same
  core/ext_process/rx_quality_view as the MH cell (median (range), n; FX.25 share);
- series(rec): (ts, level) oldest first, the time course; spark_points(...) its line in a small box.
A record without reception samples gives None / [] - nothing is shown then, never an error.
"""
from collections.abc import Mapping

import UserDB.peer_params_model as pp      # pure (IMPORT_PURE), named by its module
import core.ext_process.rx_quality_view as rqv     # pure display model of DEV-Direwolf (IMPORT_PURE)


def _samples(rec, kind) -> list:
    if not isinstance(rec, Mapping):
        return []
    samples = rec.get('samples')
    rows = samples.get(kind) if isinstance(samples, Mapping) else None
    out = []
    for smp in rows or ():
        if isinstance(smp, (list, tuple)) and len(smp) >= 3 and isinstance(smp[0], (int, float)) \
                and isinstance(smp[2], (int, float)) and not isinstance(smp[0], bool):
            out.append(smp)
    return sorted(out, key=lambda s: s[2])


def summary_of(rec):
    """ {rx_level: {med, lo, hi, n}, rx_fec: {fx25_share, n}, last_level, last_fec} as ext.rx_quality gives it,
        None without reception samples """
    level, fec = _samples(rec, 'rx_level'), _samples(rec, 'rx_fec')
    if not level and not fec:
        return None
    st = pp.rx_stats({'samples': {'rx_level': level, 'rx_fec': fec}})
    out = {}
    lvl = st.get('rx_level')
    if lvl:
        out['rx_level'] = {'med': lvl['med'], 'lo': lvl['lo'], 'hi': lvl['hi'], 'n': lvl['count']}
        out['last_level'] = level[-1][0]
    if st.get('rx_fec_share') is not None:
        out['rx_fec'] = {'fx25_share': st['rx_fec_share'], 'n': st['rx_fec_n']}
        out['last_fec'] = int(fec[-1][0])
    return out


def rows(rec, text) -> list:
    """ [(label, value)] for the station view; text(key) -> the label in the GUI language """
    return [(text(key), value) for key, value in rqv.detail_rows(summary_of(rec))]


def line(rec, text) -> str:
    """ one line: 'Receive level: 52 (40-61), n=12 · FX.25 share: 25 %, n=12'; '' without samples """
    return ' · '.join(f'{label}: {value}' for label, value in rows(rec, text))


def series(rec) -> list:
    """ the level over time: [(ts, level)], oldest first """
    return [(s[2], s[0]) for s in _samples(rec, 'rx_level')]


def spark_points(points, width: int, height: int, pad: int = 3) -> list:
    """ the line of (ts, level) in a box width x height: [x0, y0, x1, y1, ...]; the lowest level at the bottom,
        the highest at the top (one level or one point: the middle). [] for fewer than two points """
    if len(points) < 2:
        return []
    t0, t1 = points[0][0], points[-1][0]
    lo = min(v for _t, v in points)
    hi = max(v for _t, v in points)
    span_t = (t1 - t0) or 1
    span_v = hi - lo
    inner_w, inner_h = max(1, width - 2 * pad), max(1, height - 2 * pad)
    out = []
    for i, (ts, val) in enumerate(points):
        x = pad + (inner_w * (ts - t0) / span_t if t1 != t0 else inner_w * i / (len(points) - 1))
        y = pad + (inner_h / 2 if not span_v else inner_h * (hi - val) / span_v)
        out += [round(x, 1), round(y, 1)]
    return out


HINTS = (('fx25tx', 'dw_rxq_hint_fx25', 'fx25'), ('il2ptx', 'rxq_hint_il2p', 'il2p'))


def hints(summary, own) -> list:
    """ PRIO 99 c: [(field, text key)] of the hints 'station sends FX.25 / IL2P, own transmit of this port is off'
        (rx_quality_view.fx25_hint / il2p_hint). own: ext.rx_own_fec of the port {fx25tx (0 off), il2ptx (-1 off)};
        a value None (not known) or no answer gives no hint - better none than a wrong one """
    if not isinstance(own, Mapping) or summary is None:
        return []
    out = []
    fx25, il2p = own.get('fx25tx'), own.get('il2ptx')
    if isinstance(fx25, int) and not isinstance(fx25, bool) and rqv.fx25_hint(summary, fx25 != 0):
        out.append(HINTS[0][:2])
    if isinstance(il2p, int) and not isinstance(il2p, bool) and rqv.il2p_hint(summary, il2p >= 0):
        out.append(HINTS[1][:2])
    return out


def merged(live, rec):
    """ the live summary of ext.rx_quality (IL2P counts only there) over the one of the record """
    base = summary_of(rec) or {}
    if isinstance(live, Mapping):
        base = dict(base, **{k: v for k, v in live.items() if v is not None})
    return base or None


# ---------------------------------------------------------------------------------------------- PRIO 162 S4
# The station view "Days" (sketch DEV-Direwolf/planung/SKIZZE_P162_GUETE_MH_STATISTIK.md 3.1): up to 90 day values
# of the MH entry (mh.rxq: days [[date ordinal, med, min, max, frames, fx25, il2p], ...]) as the median line with the
# band min..max behind it. "Hours" stays the 32 minute values of peer_params above.
def day_rows(stored, now=None, days: int = 90) -> list:
    """ (date ordinal, med, min, max, frames) of the answer of mh.rxq, oldest first; [] without day values """
    return list(rqv.day_series(stored, now, days)) if isinstance(stored, Mapping) else []


def band_points(rows, width: int, height: int, pad: int = 3):
    """ (median line [x0, y0, ...], band polygon [x, y, ...]) of the day rows in a box width x height: the days
        side by side (a missing day leaves its gap on the x axis), the lowest minimum at the bottom, the highest
        maximum at the top. ([], []) for fewer than two days """
    if len(rows) < 2:
        return [], []
    d0, d1 = rows[0][0], rows[-1][0]
    lo = min(r[2] for r in rows)
    hi = max(r[3] for r in rows)
    span_d = (d1 - d0) or 1
    span_v = hi - lo
    inner_w, inner_h = max(1, width - 2 * pad), max(1, height - 2 * pad)

    def x_of(day):
        return round(pad + inner_w * (day - d0) / span_d, 1)

    def y_of(val):
        return round(pad + (inner_h / 2 if not span_v else inner_h * (hi - val) / span_v), 1)
    line, top, bottom = [], [], []
    for day, med, low, high, _n in rows:
        line += [x_of(day), y_of(med)]
        top += [x_of(day), y_of(high)]
        bottom = [x_of(day), y_of(low)] + bottom
    return line, top + bottom


def day_tip(rows, fmt_day) -> str:
    """ the tooltip of the day line: 'first – last, k days, n=frames'; fmt_day(date ordinal) -> text """
    if not rows:
        return ''
    return f'{fmt_day(rows[0][0])} – {fmt_day(rows[-1][0])}, {len(rows)} d, n={sum(r[4] for r in rows)}'
