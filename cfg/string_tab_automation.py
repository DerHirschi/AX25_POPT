"""
Automation / GPIO texts (DEV-Automation), merged into cfg/string_tab.STR_TABLE.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, plus ESP (index 10, like
string_tab_SP.py). DE/EN written by hand, the other languages translated by an AI agent;
placeholders {pin}, {name}, {func}, {holder} stay as they are.
"""

STR_TABLE_AUTOMATION = {
    'gpio_pinwarn_title': (
        'GPIO-Pin prüfen',
        'Check GPIO pin',
        'GPIO-pin controleren',
        'Vérifier la broche GPIO',
        'Zkontrolovat pin GPIO',
        'Sprawdź pin GPIO',
        'Verificar pino GPIO',
        'Controlla pin GPIO',
        'Проверка вывода GPIO',
        'Перевірка виводу GPIO',
        'Comprobar pin GPIO',
    ),
    'gpio_pinwarn_head': (
        'Pin {pin} ist möglicherweise schon in Gebrauch:',
        'Pin {pin} may already be in use:',
        'Pin {pin} is mogelijk al in gebruik:',
        'La broche {pin} est peut-être déjà utilisée :',
        'Pin {pin} je možná již používán:',
        'Pin {pin} może być już w użyciu:',
        'O pino {pin} pode já estar em uso:',
        'Il pin {pin} potrebbe essere già in uso:',
        'Вывод {pin}, возможно, уже используется:',
        'Вивід {pin}, можливо, вже використовується:',
        'El pin {pin} puede estar ya en uso:',
    ),
    'gpio_pinwarn_bus': (
        'reserviert für {name}',
        'reserved for {name}',
        'gereserveerd voor {name}',
        'réservée pour {name}',
        'vyhrazen pro {name}',
        'zarezerwowany dla {name}',
        'reservado para {name}',
        'riservato per {name}',
        'зарезервирован для {name}',
        'зарезервований для {name}',
        'reservado para {name}',
    ),
    'gpio_pinwarn_alt': (
        'steht gerade auf Funktion {func}',
        'currently set to function {func}',
        'staat nu op functie {func}',
        'actuellement en fonction {func}',
        'právě nastaven na funkci {func}',
        'obecnie ustawiony na funkcję {func}',
        'atualmente na função {func}',
        'attualmente impostato sulla funzione {func}',
        'сейчас в режиме {func}',
        'зараз у режимі {func}',
        'actualmente en la función {func}',
    ),
    'gpio_pinwarn_busy': (
        'belegt von {holder}',
        'held by {holder}',
        'bezet door {holder}',
        'occupée par {holder}',
        'obsazen: {holder}',
        'zajęty przez {holder}',
        'ocupado por {holder}',
        'occupato da {holder}',
        'занят: {holder}',
        'зайнятий: {holder}',
        'ocupado por {holder}',
    ),
    'gpio_pinwarn_ask': (
        'PoPT schaltet den Pin auf GPIO um. Das kann den Bus oder ein angeschlossenes Gerät stören. '
        'Trotzdem übernehmen?',
        'PoPT switches the pin to GPIO. This can disturb the bus or a connected device. Take it anyway?',
        'PoPT schakelt de pin om naar GPIO. Dit kan de bus of een aangesloten apparaat storen. '
        'Toch overnemen?',
        'PoPT bascule la broche en GPIO. Cela peut perturber le bus ou un appareil connecté. '
        'La prendre quand même ?',
        'PoPT přepne pin na GPIO. To může narušit sběrnici nebo připojené zařízení. Přesto převzít?',
        'PoPT przełączy pin na GPIO. Może to zakłócić magistralę lub podłączone urządzenie. '
        'Mimo to przejąć?',
        'O PoPT muda o pino para GPIO. Isto pode perturbar o barramento ou um dispositivo ligado. '
        'Assumir mesmo assim?',
        'PoPT commuta il pin su GPIO. Ciò può disturbare il bus o un dispositivo collegato. '
        'Prenderlo comunque?',
        'PoPT переключит вывод в режим GPIO. Это может нарушить работу шины или подключённого '
        'устройства. Всё равно занять?',
        'PoPT перемкне вивід у режим GPIO. Це може порушити роботу шини або підключеного пристрою. '
        'Все одно зайняти?',
        'PoPT cambia el pin a GPIO. Esto puede perturbar el bus o un dispositivo conectado. '
        '¿Tomarlo de todos modos?',
    ),
}
