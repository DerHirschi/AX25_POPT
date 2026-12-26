"""PRIO 101: frozen example answers of the facade after DEV-Core/berichte/SKIZZE_PRIO101_CORE.md 4 (net.graph,
net.route) and 2.4a (livepath.edges) - the GUI builds against them before the core has them (N177). Calls
MD<n>xxx, positions in fields JO/JN; frozen as the facade delivers snapshots (MappingProxyType, tuple)."""
from core.ui_port.plain import freeze

NOW = 1798300000.0

GRAPH = {
    'version': 7, 'built': NOW, 'truncated': 0,
    'stations': [
        ['MD1OWN', 'OWN', 'own', 51.5, 7.5, 'userdb', NOW, []],
        ['MD2DIG', '', 'digi', 51.6, 7.2, 'mh_loc', NOW - 60, []],
        ['MD3NOD', 'NODE3', 'node', 51.9, 8.1, 'userdb', NOW - 300, []],
        ['MD4NOD', 'NODE4', 'node', 52.4, 9.7, 'aprs', NOW - 7200, []],
        ['MD5NOD', 'NODE5', 'node', 48.1, 11.6, 'userdb', NOW - 90000, []],
        ['MD6USR', '', 'user', None, None, '', NOW - 30, []],
        ['MD7XYZ', '', 'unknown', None, None, '', NOW - 10, ['unproven']],
        ['MD8BBS', '', 'bbs', 50.1, 8.7, 'userdb', NOW - 600, []],
    ],
    'edges': [
        ['MD1OWN', 'MD2DIG', 'ax25', 'proven', NOW - 60, 40, 1, None, None, 'both'],
        ['MD2DIG', 'MD6USR', 'ax25', 'reported', NOW - 30, 3, 1, None, None, 'ab'],
        ['MD1OWN', 'MD3NOD', 'netrom_link', 'proven', NOW - 300, 120, 2, 200, 80, 'both'],
        ['MD3NOD', 'MD4NOD', 'netrom_link', 'reported', NOW - 7200, 10, -1, 180, None, 'both'],
        ['MD1OWN', 'MD4NOD', 'netrom_link', 'reported', NOW - 7200, 2, 2, 90, None, 'both'],
        ['MD4NOD', 'MD5NOD', 'netrom_link', 'reported', NOW - 90000, 5, -1, 150, None, 'both'],
        ['MD3NOD', 'MD5NOD', 'netrom_route', 'reported', NOW - 300, 1, 2, 120, None, 'both'],
        ['MD3NOD', 'MD7XYZ', 'onward', 'uncertain', NOW - 10, 1, 2, None, None, 'ab'],
        ['MD1OWN', 'MD8BBS', 'bbs', 'reported', NOW - 600, 12, -1, None, None, 'both'],
        ['MD1OWN', 'MD2DIG', 'ax25', 'reported', NOW - 30, 2, 1, None, None, 'both'],    # twice: merged
        ['MD1OWN', 'MD1OWN', 'ax25', 'proven', NOW, 1, 1, None, None, 'both'],           # loop: skipped
        ['MD1OWN', 'MD9ODD', 'wormhole', 'proven', NOW, 1, 1, None, None, 'both'],       # unknown layer: skipped
        'not a row',
    ],
}

ROUTE = {
    'dest_known': True, 'nearest': '',
    'paths': [
        {'cost': 190.0, 'hops': [['MD1OWN', 'MD3NOD', 'netrom_link', 'proven', 80.0],
                                 ['MD3NOD', 'MD7XYZ', 'onward', 'uncertain', 110.0]], 'connect_hint': ''},
        {'cost': 300.0, 'hops': [['MD1OWN', 'MD2DIG', 'ax25', 'proven', 100.0],
                                 ['MD2DIG', 'MD6USR', 'ax25', 'reported', 200.0]],
         'connect_hint': 'C MD6USR via MD2DIG'},
        {'cost': 1.0, 'hops': []},                                                          # no hops: skipped
    ],
}

LIVE_EDGES = {'edges': [
    ['MD1OWN', 'MD2DIG', 1, 'digi', NOW - 100, NOW - 60, 4, True],
    ['MD2DIG', 'MD3NOD', 1, 'node_ax25', NOW - 90, NOW - 50, 1, False],
    ['MD3NOD', 'MD5NOD', 2, 'netrom', NOW - 80, NOW - 40, 2, True],
    ['MD5NOD', 'MD7XYZ', 2, 'uncertain', NOW - 70, NOW - 30, 1, False],
]}

FWD_NET = {      # bbs.fwd_net after DEV-BBS/berichte/SKIZZE_PRIO101_BBS.md 4 (no user calls, no BIDs)
    'own': 'MD1BBS', 'days': 30, 'more': False,
    'nodes': [
        {'call': 'MD2BBS', 'address': 'MD2BBS.#NRW.DEU.EU', 'region': '', 'first': NOW - 86400 * 20,
         'last': NOW - 3600, 'partner': True, 'reachable': 'netrom', 'passive': False},
        {'call': 'MD3BBS', 'address': 'MD3BBS.#BAY.DEU.EU', 'region': '', 'first': NOW - 86400 * 5,
         'last': NOW - 7200, 'partner': False, 'reachable': 'mh', 'passive': True},
        {'call': 'MD4BBS', 'address': '', 'region': 'EU', 'first': None, 'last': None, 'partner': False,
         'reachable': '', 'passive': False},
    ],
    'edges': [
        {'src': 'MD1BBS', 'dst': 'MD2BBS', 'n': 120, 'n_bl': 40, 'med_s': 30, 'last_day': NOW - 3600},
        {'src': 'MD2BBS', 'dst': 'MD1BBS', 'n': 80, 'n_bl': 10, 'med_s': 25, 'last_day': NOW - 3600},
        {'src': 'MD2BBS', 'dst': 'MD3BBS', 'n': 12, 'n_bl': 2, 'med_s': 300, 'last_day': NOW - 7200},
        {'src': 'MD3BBS', 'dst': 'MD4BBS', 'n': 3, 'n_bl': 0, 'med_s': 900, 'last_day': None},
        {'src': 'MD3BBS', 'dst': 'MD3BBS', 'n': 1},                               # loop: skipped
    ],
    'origins': [{'origin': 'MD4BBS', 'via': 'MD2BBS', 'n': 3, 'med_hops': 2.0}],
    'partners': {'MD2BBS': {'bps': 1200, 'runs': 40, 'aborts': 1, 'down': False, 'fail_since': None,
                            'last_good': NOW - 3600, 'balance_pn': True, 'bl_group': 'A'}},
}


def frozen(value):
    return freeze(value)
