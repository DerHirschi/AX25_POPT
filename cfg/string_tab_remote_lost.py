"""
KOORDINATION>GUI-2-176 (R83, user): the remote GUI after its login ended - the band of the main window, the
title of every window, 'Reconnect ...' (menu and band), the settings that save nothing meanwhile
(gui/remote_connect/lost_banner.py, remote_link.py). Complete rows: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
"""

_FULL_REMOTE_LOST = {
    'rcon_lost_banner': (
        'Verbindung zum Kern getrennt ({why}, {time}) – angezeigte Daten sind veraltet.',
        'Connection to the core lost ({why}, {time}) – the data shown are out of date.',
        'Verbinding met de kern verbroken ({why}, {time}) – de getoonde gegevens zijn verouderd.',
        'Connexion au noyau perdue ({why}, {time}) – les données affichées sont périmées.',
        'Spojení s jádrem přerušeno ({why}, {time}) – zobrazená data jsou zastaralá.',
        'Połączenie z rdzeniem przerwane ({why}, {time}) – pokazane dane są nieaktualne.',
        'Ligação ao núcleo perdida ({why}, {time}) – os dados mostrados estão desatualizados.',
        'Connessione al core persa ({why}, {time}) – i dati mostrati non sono aggiornati.',
        'Связь с ядром потеряна ({why}, {time}) – показанные данные устарели.',
        'Зв’язок з ядром втрачено ({why}, {time}) – показані дані застаріли.',
        'Conexión con el núcleo perdida ({why}, {time}) – los datos mostrados están desactualizados.'),
    'rcon_stale_since': (
        'keine Verbindung – Stand {}', 'no connection – as of {}', 'geen verbinding – stand {}',
        'pas de connexion – état {}', 'bez spojení – stav {}', 'brak połączenia – stan {}',
        'sem ligação – estado {}', 'nessuna connessione – stato {}', 'нет связи – данные на {}',
        'немає зв’язку – дані на {}', 'sin conexión – estado {}'),
    'rcon_reconnect': (
        'Neu verbinden …', 'Reconnect …', 'Opnieuw verbinden …', 'Se reconnecter …', 'Znovu připojit …',
        'Połącz ponownie …', 'Voltar a ligar …', 'Riconnetti …', 'Подключиться снова …',
        'Під’єднатися знову …', 'Volver a conectar …'),
    'rcon_reconnect_new': (
        'Neu verbinden (neues Zertifikat) …', 'Reconnect (new certificate) …',
        'Opnieuw verbinden (nieuw certificaat) …', 'Se reconnecter (nouveau certificat) …',
        'Znovu připojit (nový certifikát) …', 'Połącz ponownie (nowy certyfikat) …',
        'Voltar a ligar (novo certificado) …', 'Riconnetti (nuovo certificato) …',
        'Подключиться снова (новый сертификат) …', 'Під’єднатися знову (новий сертифікат) …',
        'Volver a conectar (certificado nuevo) …'),
    'rcon_reconnect_off': (
        'Neu verbinden … (verbunden)', 'Reconnect … (connected)', 'Opnieuw verbinden … (verbonden)',
        'Se reconnecter … (connecté)', 'Znovu připojit … (připojeno)', 'Połącz ponownie … (połączono)',
        'Voltar a ligar … (ligado)', 'Riconnetti … (connesso)', 'Подключиться снова … (подключено)',
        'Під’єднатися знову … (під’єднано)', 'Volver a conectar … (conectado)'),
    'rcon_save_lost': (
        'Keine Verbindung zum Kern – nichts gespeichert. Erst neu verbinden.',
        'No connection to the core – nothing saved. Reconnect first.',
        'Geen verbinding met de kern – niets opgeslagen. Eerst opnieuw verbinden.',
        'Pas de connexion au noyau – rien enregistré. Se reconnecter d’abord.',
        'Bez spojení s jádrem – nic neuloženo. Nejprve se znovu připojte.',
        'Brak połączenia z rdzeniem – nic nie zapisano. Najpierw połącz ponownie.',
        'Sem ligação ao núcleo – nada guardado. Primeiro voltar a ligar.',
        'Nessuna connessione al core – nulla salvato. Prima riconnettersi.',
        'Нет связи с ядром – ничего не сохранено. Сначала подключитесь снова.',
        'Немає зв’язку з ядром – нічого не збережено. Спершу під’єднайтеся знову.',
        'Sin conexión con el núcleo – nada guardado. Primero vuelva a conectar.'),
}

STR_TABLE_REMOTE_LOST = dict(_FULL_REMOTE_LOST)
