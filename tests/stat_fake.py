"""Test helpers (DEV-Statistik): frames, a controllable clock and a recording DB for the port statistic.

Column layout of a PortStatistic row as returned by ``SELECT *`` (both backends, sql_db/sql_str.py).
Readers (CLI PSTAT, core/statistics/port_provider.py) access rows by position, so the layout is part of the
interface and is pinned in the tests.
"""
from datetime import datetime

PORTSTAT_COLUMNS = (
    'ID', 'time', 'port_id', 'N_pack',
    'I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UA', 'UI', 'FRMR',
    'n_I', 'n_SABM', 'n_DM', 'n_DISC', 'n_REJ', 'n_SREJ', 'n_RR', 'n_RNR', 'n_UA', 'n_UI', 'n_FRMR',
    'DATA_W_HEADER', 'DATA',
)
COL = {name: idx for idx, name in enumerate(PORTSTAT_COLUMNS)}


def frame(flag='I', raw_len=30, payload_len=14, from_call='MD1AAA', to_call='MD2BBB'):
    """Frame configuration as produced by AX25Frame.get_frame_conf() (only the keys the statistic reads)."""
    return {
        'ctl_flag': flag,
        'ax25_raw': b'\x00' * raw_len,
        'payload_len': payload_len,
        'from_call_str': from_call,
        'to_call_str': to_call,
        'via_calls_str_c_bit': [],
        'rx_time': datetime(2026, 12, 19, 10, 0, 0),
    }


def make_clock(start: datetime):
    """datetime subclass whose now() returns Clock.current (patch the module's 'datetime' name with it)."""

    class Clock(datetime):
        current = start

        @classmethod
        def now(cls, tz=None):
            return cls.current

    return Clock


class RecordingDB:
    """Stands in for SQL_Database: records PortStat_insert_data() calls (copies of the dicts)."""

    def __init__(self):
        self.rows = []

    def PortStat_insert_data(self, data_struc: dict):
        self.rows.append(dict(data_struc))


def row(time_str, port_id=0, **values):
    """A PortStatistic row tuple (SELECT * layout) with the given column values, rest 0."""
    out = [0] * len(PORTSTAT_COLUMNS)
    out[COL['ID']] = values.pop('ID', 1)
    out[COL['time']] = time_str
    out[COL['port_id']] = port_id
    for key, val in values.items():
        out[COL[key]] = val
    return tuple(out)
