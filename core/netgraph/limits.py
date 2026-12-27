"""
Limits of the network picture (doc/protokolle/NETZ_LAGEBILD.md §9). Measured with AGENTS/tools/ram_n174.py before
the facade is released.
"""
GRAPH_NODES_MAX = 1500          # stations in one answer of net.graph
GRAPH_EDGES_MAX = 4000          # edges in one answer of net.graph
SEARCH_NODES_MAX = 2000         # search room of net.route
AX25_HOPS_MAX = 12              # hops of an AX.25 way
AX25_DIGIS_MAX = 8              # digis in an AX.25 connect text (the AX.25 address field)
NR_CHAIN_MAX = 8                # links of a NET/ROM chain of hand connects
NR_SEARCH_NODES = 2000          # search room of net.nr_route
NRR_PROVEN_S = 1800             # an NRR way younger than this is 'proven'
LIVE_PATH_HOPS = 32             # path per channel
EDGES_MAX = 5000                # live edge list (D4)
EDGES_PORT_MAX = 1000
EDGE_NEXT_MAX = 64
STATION_EDGES_MAX = 200         # net.station
GRAPH_CACHE_S = 30.0
GRAPH_CACHE_MAX = 4
SINCE_H_DEFAULT = 24
SINCE_H_MAX = 720
