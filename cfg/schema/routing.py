"""
Schema of the routing settings (config key 'routing', core/routing/config.py getNew_routing_cfg).
Local only (LOCAL_ONLY_SECTIONS, L17): nothing here is remote. Every change takes effect without
a restart (RoutingAdmin.apply_config -> engine.reload_config).
Label, help and unit come from the parameter reference core/routing/param_doc.py (PRIO 40, one
source for manual, tooltips and schema); limits from the routing modules (param_doc.value_range).
Not described here (tables, DEV-Config): links, local, check.blocked, auto.ports, auto.ctext_hold, ip.routes, ip.arp,
ip.ports, ip.servers, route_quality. Internal: version, cli_rights, migrated_from, params_rev.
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
