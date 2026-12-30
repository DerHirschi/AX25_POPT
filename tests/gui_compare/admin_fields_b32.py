"""
B32 SOLL: build gui_compare/admin_fields_b32.json from the dump of the three role runs (admin, operator, viewer):
    POPT_FUNK_GC_DUMP=1 suite_split.sh <log> "*compare_role_*"   (with a module of ROLE = "admin" next to them)
    python3 tests/gui_compare/admin_fields_b32.py <log>.*.log > tests/gui_compare/admin_fields_b32.json
A field counts when admin sees it remote as local and the role not; its form is what the role sees instead.
"""
import json, sys, glob, re
takes = {}
for f in sys.argv[1:]:
    for line in open(f, errors='replace'):
        i = line.find('GC176J ')
        if i < 0: continue
        d = json.loads(line[i + 7:])
        takes.setdefault(d['role'], {})[d['key']] = d['rows']
def rows(lst): return {r[0]: [r[1], r[2]] for r in lst}
def filled(v):
    if v is None: return False
    kind, val = v
    if kind == 'tree': return bool(val.get('rows'))
    return str(val).strip() not in ('', '–', '-', '0', 'None', '[]')
def form(lv, rv):
    if rv is None or not filled(rv): return 'empty'
    if lv[0] == 'tree': return 'rows_hidden'
    if '***' in str(rv[1]): return 'redacted'
    return 'notice'
out = {}
adm = takes.get('admin', {})
for role in ('operator', 'viewer'):
    for key, (loc, rem) in takes.get(role, {}).items():
        if key not in adm: continue
        L, R, A = rows(loc), rows(rem), rows(adm[key][1])
        for path, lv in L.items():
            if not filled(lv) or A.get(path) != lv: continue       # admin sees it as local
            if R.get(path) == lv: continue                         # the role sees it too: not gated
            out.setdefault(role, {}).setdefault(key, {})[path] = form(lv, R.get(path))
json.dump(out, sys.stdout, indent=1, sort_keys=True)
print('\n# counts', {r: (len(v), sum(len(x) for x in v.values())) for r, v in out.items()}, file=sys.stderr)
