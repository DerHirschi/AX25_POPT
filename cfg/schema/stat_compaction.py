"""
Schema of the statistics retention (config key 'stat_compaction', cfg/stat_compaction_cfg.py; DEV-Statistik S2b).
Local only (LOCAL_ONLY_SECTIONS): it is about the disk of this computer. 0 = never compact; 1 is taken as 2.
"""
from cfg.schema import P
from cfg.stat_compaction_cfg import KEEP_MAX

GROUPS = {
    'stat.compaction': ('Statistik: Aufbewahrung', 'Statistics: retention'),
}

_OWNER = 'DEV-Statistik'

ENTRIES = [
    P('stat_compaction.minute_keep_days', 'stat.compaction',
      ('Minutenwerte aufbewahren (Tage, 0 = immer)', 'Keep minute values (days, 0 = always)'),
      ('Ältere Minutenwerte der Statistik werden zu Stundenwerten verdichtet, 0 = nie. Ab Werk 30.',
       'Older minute values of the statistics are compacted to hours, 0 = never. Default 30.'),
      'int', range=(0, KEEP_MAX), unit='d', owner=_OWNER),
    P('stat_compaction.hour_keep_days', 'stat.compaction',
      ('Stundenwerte aufbewahren (Tage, 0 = immer)', 'Keep hour values (days, 0 = always)'),
      ('Ältere Stundenwerte der Statistik werden zu Tageswerten verdichtet, 0 = nie. Ab Werk 400.',
       'Older hour values of the statistics are compacted to days, 0 = never. Default 400.'),
      'int', range=(0, KEEP_MAX), unit='d', owner=_OWNER),
]
