"""
A12 remote monitor (KOORDINATION>GUI-2-178, R83): a remote login without the monitor (operator, viewer - the core
gives it to the admin only), and entries the core's monitor ring dropped (gui/guiMain/guiMain.monitor_locked /
monitor_lost, the side tab's filter line, the station monitor). Complete rows: DE, EN, NL, FR, CZ, PL, PT, IT, RU,
UA, ESP.
"""

_FULL_MON_REMOTE = {
    'mon_admin_only': (
        'Monitor gesperrt: in der Fern-GUI nur für admin.', 'Monitor locked: in the remote GUI for admin only.',
        'Monitor vergrendeld: in de GUI op afstand alleen voor admin.',
        'Moniteur verrouillé : dans la GUI distante réservé à admin.',
        'Monitor uzamčen: ve vzdáleném GUI jen pro admin.', 'Monitor zablokowany: w zdalnym GUI tylko dla admin.',
        'Monitor bloqueado: na GUI remota só para admin.', 'Monitor bloccato: nella GUI remota solo per admin.',
        'Монитор закрыт: в удалённом GUI только для admin.', 'Монітор закрито: у віддаленому GUI лише для admin.',
        'Monitor bloqueado: en la GUI remota solo para admin.'),
    'mon_locked_short': (
        'Monitor: nur admin', 'Monitor: admin only', 'Monitor: alleen admin', 'Moniteur : admin seul',
        'Monitor: jen admin', 'Monitor: tylko admin', 'Monitor: só admin', 'Monitor: solo admin',
        'Монитор: только admin', 'Монітор: лише admin', 'Monitor: solo admin'),
    'mon_ring_lost': (
        '— {} Monitorzeilen verloren (Puffer des Kerns voll) —', '— {} monitor lines lost (core buffer full) —',
        '— {} monitorregels verloren (buffer van de kern vol) —', '— {} lignes du moniteur perdues (tampon du noyau plein) —',
        '— {} řádků monitoru ztraceno (vyrovnávací paměť jádra plná) —',
        '— {} linii monitora utracono (bufor rdzenia pełny) —', '— {} linhas do monitor perdidas (buffer do núcleo cheio) —',
        '— {} righe del monitor perse (buffer del core pieno) —', '— {} строк монитора потеряно (буфер ядра полон) —',
        '— {} рядків монітора втрачено (буфер ядра повний) —', '— {} líneas del monitor perdidas (búfer del núcleo lleno) —'),
}

STR_TABLE_MON_REMOTE = dict(_FULL_MON_REMOTE)
