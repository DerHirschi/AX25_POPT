"""
Fern-GUI S2 order 5 (SKIZZE_FERN_GUI §6): what the APRS monitor reads from the core, over the facade
(ax25aprs/aprs_ui_port.py). The analysis and telemetry tabs refresh once a second while visible: one query
gives a view, and all calls on that view (stations, then the reports of each station) share its answer. The views
answer like the core objects they replace (AprsMonStats, TelemetryStore), so the tabs keep their code. The station symbols come from the packets and node entries the window gets anyway (no query
per packet). Tk-free.
"""
import copy
from gui.aprs import aprs_ui

SYMBOLS_MAX = 20000         # stations whose symbol the monitor keeps


def _call(call) -> str:
    return str(call or '').strip().upper()


class StatsView:
    """ as AprsMonStats for MonStatsFrame: snapshot(window), parse_errors() """

    def __init__(self, answer: dict):
        self._answer = answer

    def snapshot(self, window: str = '10m'):
        return self._answer.get(window) or self._answer.get('10m')

    def parse_errors(self) -> list:
        return [dict(e) for e in self._answer.get('errors') or []]


class TelemView:
    """ as TelemetryStore for the telemetry tab / window and the detail view: stations(), reports(call),
    definition(call) """

    def __init__(self, answer: dict):
        self._answer = answer

    def stations(self) -> list:
        return [dict(s) for s in self._answer.get('stations') or []]

    def reports(self, call: str, since: float = None) -> list:
        rows = (self._answer.get('reports') or {}).get(_call(call)) or []
        return [dict(r, analog=list(r.get('analog') or [])) for r in rows
                if since is None or r.get('time', 0) >= since]

    def definition(self, call: str) -> dict:
        defn = (self._answer.get('definitions') or {}).get(_call(call))
        if defn:
            return dict(defn)
        from ax25aprs.aprs_telemetry import new_definition      # Tk-free helper, the core's default
        return new_definition()


class MonCore:
    """ the monitor's reads: stats() / telemetry() (None without APRS or answer) """

    def __init__(self, win):
        self._win = win
        self.on_telemetry = None    # R68: called when new telemetry came (asked without waiting)

    def stats(self):
        # A15 (N165, R83): the last answer at once, renewed without waiting (on_telemetry() when a new one came) -
        # None until the first; the waiting query froze the opening ~0.25 s at 200 ms
        answer = aprs_ui.kept(self._win, 'aprs.mon_stats', None, self._telemetry_came)
        return StatsView(copy.deepcopy(answer)) if isinstance(answer, dict) else None

    def telemetry(self):
        answer = aprs_ui.kept(self._win, 'aprs.telemetry', None, self._telemetry_came)
        return TelemView(copy.deepcopy(answer)) if isinstance(answer, dict) else None

    def _telemetry_came(self):
        if self.on_telemetry is not None:
            self.on_telemetry()


class Symbols:
    """ (symbol table, symbol) of a station, kept by the rule of the core's node table: a packet with a symbol
    sets it, one without keeps the old one; objects do not change the station's symbol """

    def __init__(self, limit: int = SYMBOLS_MAX):
        self._limit = limit
        self._symbols = {}

    def get(self, call: str) -> tuple:
        return self._symbols.get(call, ('', ''))

    def _set(self, call: str, symbol):
        if not call or not symbol:
            return
        symbol = tuple(symbol)
        if symbol == ('', ''):
            return
        self._symbols.pop(call, None)
        self._symbols[call] = symbol
        while len(self._symbols) > self._limit:
            self._symbols.pop(next(iter(self._symbols)))

    def node(self, ent: dict):
        """ an entry of the node table (opening, node event) """
        if isinstance(ent, dict):
            self._set(ent.get('node_id', ''), ent.get('symbol'))

    def packet(self, pack: dict):
        """ a received packet, before the core's node table has it (its event comes later) """
        if isinstance(pack, dict) and pack.get('format', '') != 'object':
            self._set(pack.get('from', ''), (pack.get('symbol_table', ''), pack.get('symbol', '')))
