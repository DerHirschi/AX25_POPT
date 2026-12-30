"""
Schema of the routing settings (config key 'routing', core/routing/config.py getNew_routing_cfg).
Local only (LOCAL_ONLY_SECTIONS, L17): nothing here is remote. Every change takes effect without
a restart (RoutingAdmin.apply_config -> engine.reload_config).
Label, help and unit come from the parameter reference core/routing/param_doc.py (PRIO 40, one
source for manual, tooltips and schema); limits from the routing modules (param_doc.value_range).
Not described here (tables, DEV-Config): links, local, check.blocked, auto.ports, auto.ctext_hold, ip.routes, ip.arp,
ip.ports, route_quality. Internal: version, cli_rights, migrated_from, params_rev.
ip.servers (PRIO 105, servers on the NET/ROM IP) is described per server name: a name is a key of its own, and two
names hold a dot - routing.ip.servers.*.on/port (pop3, nntp, smtp), routing.ip.servers.web.*.on/port (web.bbs),
routing.ip.servers.telnet.*.on/port (telnet.<port id>). Texts and range from param_doc 'ip.servers.*.on' / '.port'.
The schema gives the form; which names exist decides core/routing/ip/ip_config.normalize_ip_cfg (server_name_ok):
web.gui, web.sys and unknown names are dropped when read, never a switch (N184).
"""
from cfg.schema import P
from core.routing import param_doc as D
from core.routing.debug_const import CATEGORIES

_OWNER = 'DEV-NetRom'

GROUPS = {('routing' if g == 'node' else f'routing.{g}'): (t_de, t_en)
          for g, (t_de, t_en, _i, _j) in D.GROUPS.items() if g != 'links'}

# key -> (type, extra P() arguments) where not 'int with range' / 'bool'
_TYPES = {
    'node_call': ('call', {}),
    'alias': ('str', dict(max_len=6)),
    'check.links': ('list', dict(item_type='call')),
    'ip.my_ip': ('str', dict(max_len=18)),          # type 'ip' after the integration of feature/config
    'ip.kernel.dev': ('str', dict(max_len=15)),
    'ip.kernel.ip': ('str', dict(max_len=18)),
    'ip.no_ip_links': ('list', dict(item_type='call')),
    'ip.allowed_nets': ('list', dict(item_type='str', max_len=18)),     # PRIO 105, 'a.b.c.d/bits'
    'debug.categories': ('list', dict(item_type='choice', choices=tuple((c, (c, c)) for c in CATEGORIES))),
    'debug.frame_calls': ('list', dict(item_type='call')),
    'beacon.status_ports': ('list', dict(item_type='port_id')),
    'beacon.metric_ports': ('list', dict(item_type='port_id')),
    'axip_share.allow': ('list', dict(item_type='str', max_len=47)),     # 'ip:port', '[ipv6]:port' (NETROM-107)
    'stability.mode': ('choice', dict(choices=(('off', ('aus', 'off')), ('observe', ('beobachten', 'observe')),
                                               ('active', ('aktiv', 'active'))))),      # PRIO 96
    'stability.trusted': ('list', dict(item_type='call')),                                  # PRIO 96 stage D
    'reach.mode': ('choice', dict(choices=(('off', ('aus', 'off')), ('observe', ('beobachten', 'observe')),
                                           ('soft', ('weich', 'soft')), ('strict', ('streng', 'strict'))))),  # P181
    'reach.auto_mode': ('choice', dict(choices=(('observe', ('beobachten', 'observe')), ('soft', ('weich', 'soft')),
                                                ('strict', ('streng', 'strict'))))),
    'reach.exempt': ('list', dict(item_type='call')),
    'stability.quarantine_calls': ('list', dict(item_type='call')),                         # audit B15
}
# keys of param_doc that are no single value (tables, per port, pairs): DEV-Config's table type
NOT_IN_SCHEMA = ('check.blocked', 'route_quality')


def _group(key: str) -> str:
    group = D.DOC[key].group
    return 'routing' if group == 'node' else f'routing.{group}'


def _entry(key: str):
    doc = D.DOC[key]
    rng = D.value_range(key)
    typ, extra = _TYPES.get(key, ('int', {}) if rng is not None else ('bool', {}))
    if typ == 'int':
        extra = dict(extra, range=rng)
    return P(f'routing.{key}', _group(key), doc.name, doc.short, typ, unit=doc.unit, owner=_OWNER, **extra)


ENTRIES = [_entry(key) for key in D.DOC if '*' not in key.split('.') and key not in NOT_IN_SCHEMA]

# PRIO 105: servers on the NET/ROM IP (core/routing/ip/ip_config.SERVER_NAMES, telnet.<port id>); the remote GUI and the
# system web have no entry (no switch at all, N184)
SERVER_BASES = ('ip.servers.*', 'ip.servers.web.*', 'ip.servers.telnet.*')


def _server_entry(base: str, field: str):
    doc = D.DOC[f'ip.servers.*.{field}']
    rng = D.value_range(f'ip.servers.*.{field}')
    typ, extra = ('int', dict(range=rng)) if rng is not None else ('bool', {})
    return P(f'routing.{base}.{field}', _group(f'ip.servers.*.{field}'), doc.name, doc.short, typ, unit=doc.unit,
             owner=_OWNER, **extra)


ENTRIES += [_server_entry(base, field) for base in SERVER_BASES for field in ('on', 'port')]
