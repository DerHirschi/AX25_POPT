"""
Texts of the QSO window's right-click menu: online compression of the connection (PRIO 92a, facade conn.comp_state /
conn.comp_set) and the User-DB sync entry (PRIO 92b; R65: opens the sync window of the channel's call). DEV-GUI-2, R64. R65: the hint for a call not proven yet (call_unproven). Complete rows: DE, EN, NL,
FR, CZ, PL, PT, IT, RU, UA, ESP. Placeholder {} keeps its place in every language.
"""

STR_TABLE_QSOMENU = {
    'qcomp_on': (
        'Komprimierung aktivieren', 'Enable compression', 'Compressie inschakelen', 'Activer la compression',
        'Zapnout kompresi', 'Włącz kompresję', 'Ativar compressão', 'Attiva compressione', 'Включить сжатие',
        'Увімкнути стиснення', 'Activar compresión'),
    'qcomp_off': (
        'Komprimierung aus', 'Compression off', 'Compressie uit', 'Compression désactivée', 'Vypnout kompresi',
        'Wyłącz kompresję', 'Desligar compressão', 'Disattiva compressione', 'Выключить сжатие',
        'Вимкнути стиснення', 'Desactivar compresión'),
    'qcomp_busy': (
        'Komprimierung wird ausgehandelt …', 'Compression being negotiated …', 'Compressie wordt onderhandeld …',
        'Compression en négociation …', 'Komprese se vyjednává …', 'Negocjacja kompresji …',
        'Compressão em negociação …', 'Compressione in negoziazione …', 'Согласование сжатия …',
        'Узгодження стиснення …', 'Compresión en negociación …'),
    'qcomp_no_peer': (
        'Komprimierung aktivieren (Gegenstation bietet kein COMP an)',
        'Enable compression (the peer does not offer COMP)',
        'Compressie inschakelen (tegenstation biedt geen COMP aan)',
        'Activer la compression (la station distante ne propose pas COMP)',
        'Zapnout kompresi (protistanice nenabízí COMP)',
        'Włącz kompresję (stacja przeciwna nie oferuje COMP)',
        'Ativar compressão (a estação remota não oferece COMP)',
        'Attiva compressione (la stazione remota non offre COMP)',
        'Включить сжатие (корреспондент не предлагает COMP)',
        'Увімкнути стиснення (кореспондент не пропонує COMP)',
        'Activar compresión (la estación remota no ofrece COMP)'),
    'qcomp_no_conn': (
        'Komprimierung (keine Verbindung)', 'Compression (no connection)', 'Compressie (geen verbinding)',
        'Compression (pas de connexion)', 'Komprese (žádné spojení)', 'Kompresja (brak połączenia)',
        'Compressão (sem ligação)', 'Compressione (nessuna connessione)', 'Сжатие (нет соединения)',
        "Стиснення (немає з'єднання)", 'Compresión (sin conexión)'),
    'qcomp_refused': (
        'Komprimierung abgelehnt: {}', 'Compression refused: {}', 'Compressie geweigerd: {}',
        'Compression refusée : {}', 'Komprese odmítnuta: {}', 'Kompresja odrzucona: {}',
        'Compressão recusada: {}', 'Compressione rifiutata: {}', 'Сжатие отклонено: {}',
        'Стиснення відхилено: {}', 'Compresión rechazada: {}'),
    # R65 (DEV-UserDB): Tools menu, the UserDB sync window on its partner list (admin only)
    'mb_uds_partners': (
        'User-DB-Sync: Partner …', 'User DB sync: partners …', 'User-DB-sync: partners …',
        'Synchro base utilisateurs : partenaires …', 'Synchronizace DB: partneři …', 'Synchronizacja bazy: partnerzy …',
        'Sincronização da BD: parceiros …', 'Sincronizzazione DB: partner …', 'Синхронизация базы: партнёры …',
        'Синхронізація бази: партнери …', 'Sincronización BD: socios …'),
    'qmenu_uds_sync': (
        'User-DB synchronisieren', 'Sync User DB', 'User-DB synchroniseren', 'Synchroniser la base utilisateurs',
        'Synchronizovat User-DB', 'Synchronizuj User-DB', 'Sincronizar User-DB', 'Sincronizza User-DB',
        'Синхронизировать User-DB', 'Синхронізувати User-DB', 'Sincronizar User-DB'),
    'call_unproven_tip': (
        'Rufzeichen, Name und Typ stammen aus der Knoten-Antwort und sind unbestätigt',
        'Call, name and type come from the node answer and are not confirmed',
        'Roepnaam, naam en type komen uit het antwoord van de node en zijn onbevestigd',
        'Indicatif, nom et type proviennent de la réponse du nœud et ne sont pas confirmés',
        'Značka, jméno a typ pocházejí z odpovědi uzlu a nejsou potvrzené',
        'Znak, imię i typ pochodzą z odpowiedzi węzła i są niepotwierdzone',
        'Indicativo, nome e tipo vêm da resposta do nó e não estão confirmados',
        'Nominativo, nome e tipo provengono dalla risposta del nodo e non sono confermati',
        'Позывной, имя и тип взяты из ответа узла и не подтверждены',
        'Позивний, ім’я і тип узято з відповіді вузла, вони не підтверджені',
        'Indicativo, nombre y tipo vienen de la respuesta del nodo y no están confirmados'),
}
