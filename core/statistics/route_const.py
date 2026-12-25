"""Route audit (PRIO 73): columns of the route table and the route kinds of the statistics provider
(core/statistics/provider.py). Here without the provider, so the route audit window can import them (S2, R58)."""
ROUTE_COLUMNS = ('id', 'target', 'path', 'port', 'last', 'heard', 'connects', 'ok', 'quality', 'hops',
                 'hops_assumed')
ROUTE_KINDS = ('ax25', 'aprs', 'netrom', 'bbs')
