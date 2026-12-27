"""
R74 H1 (GUI audit R72, GUI-2-246): the tooltips of the frame "Remote GPIO" (Settings > GPIO,
gui/settings/gpio_remote_frame.py, rg_t_*) and of the window Net > Remote GPIO (gui/automation/guiRemoteGpio.py,
rg_tw_*). Same order as every table: de, en, nl, fr, cz, pl, pt, it, ru, uk, es.
The facts follow poptGPIO/remote_gpio.py, poptGPIO/mqtt_gate.py and the help topic fern_gpio.
"""

STR_TABLE_REMOTE_GPIO_TIPS = {
    # ------------------------------------------------------------------ frame on the settings page GPIO
    'rg_t_enable': (
        'Hauptschalter für Fern-GPIO über „PRP über UI“. Ab Werk aus; ohne ihn ist kein Pin von fern lesbar oder '
        'schaltbar.',
        'Main switch of remote GPIO over "PRP over UI". Off by default; without it no pin can be read or switched '
        'from remote.',
        'Hoofdschakelaar van GPIO op afstand via "PRP over UI". Standaard uit; zonder deze is geen pin op afstand '
        'leesbaar of schakelbaar.',
        'Interrupteur principal du GPIO à distance via « PRP sur UI ». Désactivé par défaut ; sans lui, aucune broche '
        'ne peut être lue ni commutée à distance.',
        'Hlavní vypínač vzdáleného GPIO přes „PRP přes UI“. Výchozí stav vypnuto; bez něj nelze žádný pin na dálku '
        'číst ani spínat.',
        'Główny przełącznik zdalnego GPIO przez „PRP przez UI”. Domyślnie wyłączony; bez niego żadnego pinu nie można '
        'zdalnie odczytać ani przełączyć.',
        'Interruptor principal do GPIO remoto via «PRP sobre UI». Desligado por omissão; sem ele nenhum pino pode ser '
        'lido ou comutado à distância.',
        'Interruttore principale del GPIO remoto tramite «PRP su UI». Spento di fabbrica; senza di esso nessun pin si '
        'può leggere o commutare da remoto.',
        'Главный выключатель удалённого GPIO через «PRP по UI». По умолчанию выключен; без него ни один пин нельзя '
        'удалённо прочитать или переключить.',
        'Головний вимикач віддаленого GPIO через «PRP через UI». Типово вимкнений; без нього жоден пін не можна '
        'віддалено прочитати чи перемкнути.',
        'Interruptor principal del GPIO remoto mediante «PRP sobre UI». Apagado de fábrica; sin él ningún pin se '
        'puede leer ni conmutar a distancia.',
    ),
    'rg_t_read': (
        'Stationen mit dem Recht gpio.read sehen den Pegel dieses Pins (Fern-GPIO-Fenster, Befehl GPIO).',
        'Stations with the right gpio.read see the level of this pin (remote GPIO window, command GPIO).',
        'Stations met het recht gpio.read zien het niveau van deze pin (venster GPIO op afstand, opdracht GPIO).',
        'Les stations ayant le droit gpio.read voient le niveau de cette broche (fenêtre GPIO à distance, commande '
        'GPIO).',
        'Stanice s právem gpio.read vidí úroveň tohoto pinu (okno vzdáleného GPIO, příkaz GPIO).',
        'Stacje z prawem gpio.read widzą stan tego pinu (okno zdalnego GPIO, polecenie GPIO).',
        'Estações com o direito gpio.read veem o nível deste pino (janela GPIO remoto, comando GPIO).',
        'Le stazioni con il diritto gpio.read vedono il livello di questo pin (finestra GPIO remoto, comando GPIO).',
        'Станции с правом gpio.read видят уровень этого пина (окно удалённого GPIO, команда GPIO).',
        'Станції з правом gpio.read бачать рівень цього піна (вікно віддаленого GPIO, команда GPIO).',
        'Las estaciones con el derecho gpio.read ven el nivel de este pin (ventana GPIO remoto, comando GPIO).',
    ),
    'rg_t_set': (
        'Stationen mit dem Recht gpio.set dürfen diesen Ausgang schalten. Nur mit Lesen, mit einem Startwert und ohne '
        'Konflikt; die Zeile darunter sagt, was fehlt.',
        'Stations with the right gpio.set may switch this output. Only with Read, with a start value and without a '
        'conflict; the line below says what is missing.',
        'Stations met het recht gpio.set mogen deze uitgang schakelen. Alleen met Lezen, met een startwaarde en zonder '
        'conflict; de regel eronder zegt wat ontbreekt.',
        'Les stations ayant le droit gpio.set peuvent commuter cette sortie. Seulement avec Lire, avec une valeur de '
        'départ et sans conflit ; la ligne en dessous indique ce qui manque.',
        'Stanice s právem gpio.set smějí tento výstup spínat. Jen se Čtením, s výchozí hodnotou a bez konfliktu; řádek '
        'pod tím říká, co chybí.',
        'Stacje z prawem gpio.set mogą przełączać to wyjście. Tylko z Odczytem, z wartością startową i bez konfliktu; '
        'wiersz poniżej mówi, czego brakuje.',
        'Estações com o direito gpio.set podem comutar esta saída. Só com Ler, com um valor inicial e sem conflito; a '
        'linha abaixo diz o que falta.',
        'Le stazioni con il diritto gpio.set possono commutare questa uscita. Solo con Leggi, con un valore iniziale e '
        'senza conflitti; la riga sotto dice cosa manca.',
        'Станции с правом gpio.set могут переключать этот выход. Только с чтением, с начальным значением и без '
        'конфликта; строка ниже говорит, чего не хватает.',
        'Станції з правом gpio.set можуть перемикати цей вихід. Лише з читанням, з початковим значенням і без '
        'конфлікту; рядок нижче каже, чого бракує.',
        'Las estaciones con el derecho gpio.set pueden conmutar esta salida. Solo con Leer, con un valor inicial y sin '
        'conflicto; la línea de abajo dice qué falta.',
    ),
    'rg_t_name': (
        'Name des Pins in der Liste der Gegenstation, höchstens 8 Byte (ein Umlaut zählt doppelt).',
        'Name of the pin in the list of the peer station, at most 8 bytes (an accented letter counts twice).',
        'Naam van de pin in de lijst van het tegenstation, hoogstens 8 bytes (een letter met accent telt dubbel).',
        'Nom de la broche dans la liste de la station distante, 8 octets au plus (une lettre accentuée compte double).',
        'Název pinu v seznamu protistanice, nejvýše 8 bajtů (písmeno s diakritikou se počítá dvakrát).',
        'Nazwa pinu na liście stacji zdalnej, najwyżej 8 bajtów (litera ze znakiem diakrytycznym liczy się podwójnie).',
        'Nome do pino na lista da estação remota, no máximo 8 bytes (uma letra acentuada conta a dobrar).',
        'Nome del pin nell\'elenco della stazione remota, al massimo 8 byte (una lettera accentata conta doppio).',
        'Имя пина в списке станции-корреспондента, не более 8 байт (буква кириллицы считается дважды).',
        'Назва піна у списку станції-кореспондента, не більше 8 байт (літера кирилиці рахується двічі).',
        'Nombre del pin en la lista de la estación remota, como máximo 8 bytes (una letra acentuada cuenta doble).',
    ),
    'rg_t_max_on': (
        'Längste Zeit in Sekunden, die ein Schalten von fern den Pin vom Ruhewert (Startwert) weg hält; danach geht er '
        'zurück. 0 = ohne Zeitgrenze, fragt vorher.',
        'Longest time in seconds that switching from remote keeps the pin away from its rest value (start value); then '
        'it goes back. 0 = no time limit, asks first.',
        'Langste tijd in seconden dat schakelen op afstand de pin van zijn rustwaarde (startwaarde) weg houdt; daarna '
        'gaat hij terug. 0 = geen tijdslimiet, vraagt eerst.',
        'Durée maximale en secondes pendant laquelle une commande à distance éloigne la broche de sa valeur de repos '
        '(valeur de départ) ; ensuite elle y revient. 0 = sans limite, demande d\'abord.',
        'Nejdelší doba v sekundách, po kterou spínání na dálku drží pin mimo klidovou (výchozí) hodnotu; pak se vrátí. '
        '0 = bez časového limitu, nejdřív se zeptá.',
        'Najdłuższy czas w sekundach, przez który zdalne przełączenie trzyma pin poza wartością spoczynkową '
        '(startową); potem wraca. 0 = bez limitu czasu, najpierw pyta.',
        'Tempo máximo em segundos que uma comutação remota mantém o pino fora do valor de repouso (valor inicial); '
        'depois volta. 0 = sem limite de tempo, pergunta antes.',
        'Tempo massimo in secondi in cui una commutazione remota tiene il pin lontano dal valore di riposo (valore '
        'iniziale); poi torna. 0 = senza limite di tempo, chiede prima.',
        'Наибольшее время в секундах, на которое удалённое переключение уводит пин от значения покоя (начального); '
        'потом он возвращается. 0 = без ограничения, сначала спрашивает.',
        'Найбільший час у секундах, на який віддалене перемикання відводить пін від значення спокою (початкового); '
        'потім він повертається. 0 = без обмеження, спершу питає.',
        'Tiempo máximo en segundos que una conmutación remota mantiene el pin fuera de su valor de reposo (valor '
        'inicial); luego vuelve. 0 = sin límite de tiempo, pregunta antes.',
    ),
    'rg_t_max_pulse': (
        'Längster Puls von fern in Millisekunden. 0 = kein Puls.',
        'Longest pulse from remote in milliseconds. 0 = no pulse.',
        'Langste puls op afstand in milliseconden. 0 = geen puls.',
        'Impulsion à distance la plus longue en millisecondes. 0 = pas d\'impulsion.',
        'Nejdelší puls na dálku v milisekundách. 0 = žádný puls.',
        'Najdłuższy zdalny impuls w milisekundach. 0 = brak impulsu.',
        'Impulso remoto mais longo em milissegundos. 0 = sem impulso.',
        'Impulso remoto più lungo in millisecondi. 0 = nessun impulso.',
        'Самый длинный удалённый импульс в миллисекундах. 0 = без импульса.',
        'Найдовший віддалений імпульс у мілісекундах. 0 = без імпульсу.',
        'Pulso remoto más largo en milisegundos. 0 = sin pulso.',
    ),
    'rg_t_mqtt_read': (
        'Der Pin wird über MQTT angeboten: sein Zustand, ein Eingang als Binärsensor. Unabhängig von Fern-GPIO.',
        'The pin is offered over MQTT: its state, an input as a binary sensor. Independent of remote GPIO.',
        'De pin wordt via MQTT aangeboden: zijn toestand, een ingang als binaire sensor. Los van GPIO op afstand.',
        'La broche est proposée via MQTT : son état, une entrée comme capteur binaire. Indépendant du GPIO à distance.',
        'Pin se nabízí přes MQTT: jeho stav, vstup jako binární senzor. Nezávisle na vzdáleném GPIO.',
        'Pin jest udostępniany przez MQTT: jego stan, wejście jako czujnik binarny. Niezależnie od zdalnego GPIO.',
        'O pino é oferecido via MQTT: o seu estado, uma entrada como sensor binário. Independente do GPIO remoto.',
        'Il pin è offerto via MQTT: il suo stato, un ingresso come sensore binario. Indipendente dal GPIO remoto.',
        'Пин предлагается через MQTT: его состояние, вход как двоичный датчик. Независимо от удалённого GPIO.',
        'Пін пропонується через MQTT: його стан, вхід як двійковий датчик. Незалежно від віддаленого GPIO.',
        'El pin se ofrece por MQTT: su estado, una entrada como sensor binario. Independiente del GPIO remoto.',
    ),
    'rg_t_mqtt_switch': (
        'Der Ausgang darf über MQTT geschaltet werden. Nur mit „MQTT lesen“ und einer MQTT-Zeitgrenze über 0.',
        'The output may be switched over MQTT. Only with "MQTT read" and an MQTT time limit above 0.',
        'De uitgang mag via MQTT geschakeld worden. Alleen met "MQTT lezen" en een MQTT-tijdslimiet boven 0.',
        'La sortie peut être commutée via MQTT. Seulement avec « Lire MQTT » et une limite de temps MQTT supérieure '
        'à 0.',
        'Výstup lze spínat přes MQTT. Jen se „Čtením MQTT“ a časovým limitem MQTT nad 0.',
        'Wyjście można przełączać przez MQTT. Tylko z „Odczytem MQTT” i limitem czasu MQTT powyżej 0.',
        'A saída pode ser comutada via MQTT. Só com «Ler MQTT» e um limite de tempo MQTT acima de 0.',
        'L\'uscita può essere commutata via MQTT. Solo con «Leggi MQTT» e un limite di tempo MQTT sopra 0.',
        'Выход можно переключать через MQTT. Только с «Чтением MQTT» и ограничением времени MQTT больше 0.',
        'Вихід можна перемикати через MQTT. Лише з «Читанням MQTT» та обмеженням часу MQTT понад 0.',
        'La salida se puede conmutar por MQTT. Solo con «Leer MQTT» y un límite de tiempo MQTT mayor que 0.',
    ),
    'rg_t_mqtt_max': (
        'Längste Zeit in Sekunden, die MQTT den Ausgang vom Ruhewert weg hält. 0 = über MQTT nicht schaltbar.',
        'Longest time in seconds that MQTT keeps the output away from its rest value. 0 = not switchable over MQTT.',
        'Langste tijd in seconden dat MQTT de uitgang van zijn rustwaarde weg houdt. 0 = niet schakelbaar via MQTT.',
        'Durée maximale en secondes pendant laquelle MQTT éloigne la sortie de sa valeur de repos. 0 = non commutable '
        'via MQTT.',
        'Nejdelší doba v sekundách, po kterou MQTT drží výstup mimo klidovou hodnotu. 0 = přes MQTT nelze spínat.',
        'Najdłuższy czas w sekundach, przez który MQTT trzyma wyjście poza wartością spoczynkową. 0 = '
        'nieprzełączalne przez MQTT.',
        'Tempo máximo em segundos que o MQTT mantém a saída fora do valor de repouso. 0 = não comutável via MQTT.',
        'Tempo massimo in secondi in cui MQTT tiene l\'uscita lontana dal valore di riposo. 0 = non commutabile via '
        'MQTT.',
        'Наибольшее время в секундах, на которое MQTT уводит выход от значения покоя. 0 = через MQTT не переключается.',
        'Найбільший час у секундах, на який MQTT відводить вихід від значення спокою. 0 = через MQTT не перемикається.',
        'Tiempo máximo en segundos que MQTT mantiene la salida fuera de su valor de reposo. 0 = no conmutable por '
        'MQTT.',
    ),
    'rg_t_mqtt_name': (
        'Name des Pins für die MQTT-Discovery, höchstens 8 Byte.',
        'Name of the pin for the MQTT discovery, at most 8 bytes.',
        'Naam van de pin voor de MQTT-discovery, hoogstens 8 bytes.',
        'Nom de la broche pour la découverte MQTT, 8 octets au plus.',
        'Název pinu pro MQTT discovery, nejvýše 8 bajtů.',
        'Nazwa pinu dla MQTT discovery, najwyżej 8 bajtów.',
        'Nome do pino para a descoberta MQTT, no máximo 8 bytes.',
        'Nome del pin per la discovery MQTT, al massimo 8 byte.',
        'Имя пина для MQTT discovery, не более 8 байт.',
        'Назва піна для MQTT discovery, не більше 8 байт.',
        'Nombre del pin para el descubrimiento MQTT, como máximo 8 bytes.',
    ),
    'rg_t_sensor': (
        'Ein Sensor der Automation. Freigegeben werden höchstens 12 Sensoren.',
        'A sensor of the automation. At most 12 sensors can be released.',
        'Een sensor van de automatisering. Hoogstens 12 sensoren kunnen worden vrijgegeven.',
        'Un capteur de l\'automatisation. 12 capteurs au plus peuvent être autorisés.',
        'Senzor automatizace. Uvolnit lze nejvýše 12 senzorů.',
        'Czujnik automatyki. Udostępnić można najwyżej 12 czujników.',
        'Um sensor da automação. Podem ser libertados no máximo 12 sensores.',
        'Un sensore dell\'automazione. Si possono abilitare al massimo 12 sensori.',
        'Датчик автоматизации. Открыть можно не более 12 датчиков.',
        'Датчик автоматизації. Відкрити можна не більше 12 датчиків.',
        'Un sensor de la automatización. Se pueden liberar como máximo 12 sensores.',
    ),
    'rg_t_sens_read': (
        'Stationen mit dem Recht gpio.read sehen den Wert dieses Sensors (Befehl GPIO SENS).',
        'Stations with the right gpio.read see the value of this sensor (command GPIO SENS).',
        'Stations met het recht gpio.read zien de waarde van deze sensor (opdracht GPIO SENS).',
        'Les stations ayant le droit gpio.read voient la valeur de ce capteur (commande GPIO SENS).',
        'Stanice s právem gpio.read vidí hodnotu tohoto senzoru (příkaz GPIO SENS).',
        'Stacje z prawem gpio.read widzą wartość tego czujnika (polecenie GPIO SENS).',
        'Estações com o direito gpio.read veem o valor deste sensor (comando GPIO SENS).',
        'Le stazioni con il diritto gpio.read vedono il valore di questo sensore (comando GPIO SENS).',
        'Станции с правом gpio.read видят значение этого датчика (команда GPIO SENS).',
        'Станції з правом gpio.read бачать значення цього датчика (команда GPIO SENS).',
        'Las estaciones con el derecho gpio.read ven el valor de este sensor (comando GPIO SENS).',
    ),
    'rg_t_sens_pin': (
        'Nur bei 1-Wire: der BCM-Pin des Busses, an dem der Sensor hängt. Andere Sensoren haben keinen Pin.',
        'Only for 1-Wire: the BCM pin of the bus the sensor is on. Other sensors have no pin.',
        'Alleen bij 1-Wire: de BCM-pin van de bus waaraan de sensor hangt. Andere sensoren hebben geen pin.',
        'Seulement pour 1-Wire : la broche BCM du bus du capteur. Les autres capteurs n\'ont pas de broche.',
        'Jen u 1-Wire: pin BCM sběrnice, na které senzor visí. Ostatní senzory pin nemají.',
        'Tylko dla 1-Wire: pin BCM magistrali, do której podłączony jest czujnik. Inne czujniki nie mają pinu.',
        'Só para 1-Wire: o pino BCM do barramento do sensor. Os outros sensores não têm pino.',
        'Solo per 1-Wire: il pin BCM del bus del sensore. Gli altri sensori non hanno pin.',
        'Только для 1-Wire: BCM-пин шины, на которой висит датчик. У других датчиков пина нет.',
        'Лише для 1-Wire: BCM-пін шини, на якій висить датчик. Інші датчики не мають піна.',
        'Solo para 1-Wire: el pin BCM del bus del sensor. Los demás sensores no tienen pin.',
    ),
    'rg_t_confirm': (
        'Nur am Rechner des Cores: gibt den Pin frei, obwohl sein Zustand nicht lesbar ist. Vorher prüfen, dass nichts '
        'anderes den Pin benutzt.',
        'Only at the core\'s computer: releases the pin although its state cannot be read. Check first that nothing '
        'else uses the pin.',
        'Alleen op de computer van de core: geeft de pin vrij hoewel zijn toestand niet leesbaar is. Controleer eerst '
        'dat niets anders de pin gebruikt.',
        'Seulement sur l\'ordinateur du cœur : autorise la broche bien que son état soit illisible. Vérifiez d\'abord '
        'que rien d\'autre n\'utilise la broche.',
        'Jen na počítači jádra: uvolní pin, i když jeho stav nelze číst. Nejdřív ověřte, že pin nic jiného nepoužívá.',
        'Tylko na komputerze rdzenia: udostępnia pin, choć jego stanu nie da się odczytać. Najpierw sprawdź, że nic '
        'innego nie używa pinu.',
        'Só no computador do núcleo: liberta o pino embora o seu estado não seja legível. Verifique antes que nada '
        'mais usa o pino.',
        'Solo sul computer del core: abilita il pin anche se il suo stato non è leggibile. Prima controlla che '
        'nient\'altro usi il pin.',
        'Только на компьютере ядра: открывает пин, хотя его состояние не читается. Сначала проверьте, что пин больше '
        'ничем не занят.',
        'Лише на комп\'ютері ядра: відкриває пін, хоча його стан не читається. Спершу перевірте, що пін більше нічим '
        'не зайнятий.',
        'Solo en el ordenador del núcleo: libera el pin aunque su estado no se pueda leer. Compruebe antes que nada '
        'más usa el pin.',
    ),
    # ------------------------------------------------------------------ window Net > Remote GPIO
    'rg_tw_peer': (
        'Die Gegenstation (z. B. ein Pi), deren GPIO-Leiste das Fenster zeigt.',
        'The peer station (e.g. a Pi) whose GPIO header the window shows.',
        'Het tegenstation (bijv. een Pi) waarvan het venster de GPIO-header toont.',
        'La station distante (p. ex. un Pi) dont la fenêtre montre le connecteur GPIO.',
        'Protistanice (např. Pi), jejíž lištu GPIO okno ukazuje.',
        'Stacja zdalna (np. Pi), której listwę GPIO pokazuje okno.',
        'A estação remota (p. ex. um Pi) cujo conector GPIO a janela mostra.',
        'La stazione remota (p. es. un Pi) di cui la finestra mostra il connettore GPIO.',
        'Станция-корреспондент (например, Pi), разъём GPIO которой показывает окно.',
        'Станція-кореспондент (наприклад, Pi), роз\'єм GPIO якої показує вікно.',
        'La estación remota (p. ej. un Pi) cuyo conector GPIO muestra la ventana.',
    ),
    'rg_tw_own': (
        'Das eigene Rufzeichen, mit dessen Schlüssel die Frames signiert werden. Rechts in der Statuszeile steht, ob '
        'ein Schlüssel da ist.',
        'Your own call whose key signs the frames. The status line on the right says whether a key is there.',
        'De eigen roepnaam waarvan de sleutel de frames ondertekent. De statusregel rechts zegt of er een sleutel is.',
        'Votre propre indicatif dont la clé signe les trames. La ligne d\'état à droite indique s\'il y a une clé.',
        'Vlastní značka, jejímž klíčem se rámce podepisují. Stavový řádek vpravo říká, zda klíč existuje.',
        'Własny znak, którego kluczem podpisywane są ramki. Wiersz stanu po prawej mówi, czy klucz jest.',
        'O próprio indicativo cuja chave assina as tramas. A linha de estado à direita diz se há uma chave.',
        'Il proprio nominativo la cui chiave firma i frame. La riga di stato a destra dice se c\'è una chiave.',
        'Собственный позывной, ключом которого подписываются кадры. Строка состояния справа говорит, есть ли ключ.',
        'Власний позивний, ключем якого підписуються кадри. Рядок стану праворуч каже, чи є ключ.',
        'El indicativo propio cuya clave firma las tramas. La línea de estado a la derecha dice si hay una clave.',
    ),
    'rg_tw_port': (
        'Der Port, über den die UI-Frames gehen. Das Fenster merkt ihn je Gegenstation.',
        'The port the UI frames go out on. The window keeps it per peer station.',
        'De poort waarover de UI-frames gaan. Het venster onthoudt hem per tegenstation.',
        'Le port par lequel passent les trames UI. La fenêtre le garde par station distante.',
        'Port, kterým jdou rámce UI. Okno si ho pamatuje pro každou protistanici.',
        'Port, przez który idą ramki UI. Okno zapamiętuje go dla każdej stacji zdalnej.',
        'A porta por onde vão as tramas UI. A janela guarda-a por estação remota.',
        'La porta su cui escono i frame UI. La finestra la ricorda per ogni stazione remota.',
        'Порт, через который идут UI-кадры. Окно запоминает его для каждой станции.',
        'Порт, через який ідуть UI-кадри. Вікно запам\'ятовує його для кожної станції.',
        'El puerto por el que salen las tramas UI. La ventana lo recuerda por estación remota.',
    ),
    'rg_tw_path': (
        'Digipeater bis zur Gegenstation, höchstens 2, durch Leerzeichen oder Komma getrennt. Leer = direkt.',
        'Digipeaters to the peer station, at most 2, separated by blanks or commas. Empty = direct.',
        'Digipeaters naar het tegenstation, hoogstens 2, gescheiden door spaties of komma\'s. Leeg = direct.',
        'Digipeaters jusqu\'à la station distante, 2 au plus, séparés par des espaces ou des virgules. Vide = direct.',
        'Digipeatery k protistanici, nejvýše 2, oddělené mezerou nebo čárkou. Prázdné = přímo.',
        'Digipeatery do stacji zdalnej, najwyżej 2, oddzielone spacją lub przecinkiem. Puste = bezpośrednio.',
        'Digipeaters até à estação remota, no máximo 2, separados por espaços ou vírgulas. Vazio = direto.',
        'Digipeater fino alla stazione remota, al massimo 2, separati da spazi o virgole. Vuoto = diretto.',
        'Дигипитеры до станции, не более 2, через пробел или запятую. Пусто = напрямую.',
        'Дигіпітери до станції, не більше 2, через пробіл або кому. Порожньо = напряму.',
        'Digipeaters hasta la estación remota, como máximo 2, separados por espacios o comas. Vacío = directo.',
    ),
    'rg_tw_open': (
        'Zeigt die Gegenstation mit Port und Pfad. Beim Öffnen wird noch nichts gesendet.',
        'Shows the peer station with port and path. Opening sends nothing yet.',
        'Toont het tegenstation met poort en pad. Openen verzendt nog niets.',
        'Affiche la station distante avec port et chemin. L\'ouverture n\'envoie encore rien.',
        'Ukáže protistanici s portem a cestou. Otevření ještě nic neodešle.',
        'Pokazuje stację zdalną z portem i ścieżką. Otwarcie jeszcze niczego nie wysyła.',
        'Mostra a estação remota com porta e caminho. Abrir ainda não envia nada.',
        'Mostra la stazione remota con porta e percorso. L\'apertura non invia ancora nulla.',
        'Показывает станцию с портом и путём. Открытие ещё ничего не передаёт.',
        'Показує станцію з портом і шляхом. Відкриття ще нічого не передає.',
        'Muestra la estación remota con puerto y ruta. Abrir todavía no envía nada.',
    ),
    'rg_tw_new_peer': (
        'Eine neue Gegenstation eintragen: Rufzeichen, Port, Pfad und den Schlüssel vom Pi.',
        'Enter a new peer station: call, port, path and the key from the Pi.',
        'Een nieuw tegenstation invoeren: roepnaam, poort, pad en de sleutel van de Pi.',
        'Saisir une nouvelle station distante : indicatif, port, chemin et la clé du Pi.',
        'Zadat novou protistanici: značku, port, cestu a klíč z Pi.',
        'Wpisać nową stację zdalną: znak, port, ścieżkę i klucz z Pi.',
        'Registar uma nova estação remota: indicativo, porta, caminho e a chave do Pi.',
        'Inserire una nuova stazione remota: nominativo, porta, percorso e la chiave del Pi.',
        'Ввести новую станцию: позывной, порт, путь и ключ с Pi.',
        'Ввести нову станцію: позивний, порт, шлях і ключ з Pi.',
        'Introducir una nueva estación remota: indicativo, puerto, ruta y la clave del Pi.',
    ),
    'rg_tw_refresh': (
        'Fragt die Leiste jetzt ab, höchstens alle 10 s. Bei 1200 Bd dauert das etwa 3 s, über 2 Digis etwa 9 s.',
        'Asks for the header now, at most every 10 s. At 1200 Bd that takes about 3 s, over 2 digis about 9 s.',
        'Vraagt de header nu op, hoogstens elke 10 s. Bij 1200 Bd duurt dat ongeveer 3 s, via 2 digi\'s ongeveer 9 s.',
        'Interroge le connecteur maintenant, au plus toutes les 10 s. À 1200 Bd cela prend environ 3 s, via 2 digis '
        'environ 9 s.',
        'Zeptá se na lištu hned, nejvýše každých 10 s. Při 1200 Bd to trvá asi 3 s, přes 2 digi asi 9 s.',
        'Odpytuje listwę teraz, najwyżej co 10 s. Przy 1200 Bd trwa to około 3 s, przez 2 digi około 9 s.',
        'Consulta o conector agora, no máximo a cada 10 s. A 1200 Bd demora cerca de 3 s, por 2 digis cerca de 9 s.',
        'Interroga il connettore ora, al massimo ogni 10 s. A 1200 Bd ci vogliono circa 3 s, via 2 digi circa 9 s.',
        'Опрашивает разъём сейчас, не чаще раза в 10 с. На 1200 Бод это около 3 с, через 2 диги около 9 с.',
        'Опитує роз\'єм зараз, не частіше разу на 10 с. На 1200 Бод це близько 3 с, через 2 дигі близько 9 с.',
        'Consulta el conector ahora, como mucho cada 10 s. A 1200 Bd tarda unos 3 s, por 2 digis unos 9 s.',
    ),
    'rg_tw_auto': (
        'Fragt regelmäßig ab, nur solange dieses Fenster offen ist. Ab Werk aus.',
        'Asks at regular intervals, only while this window is open. Off by default.',
        'Vraagt regelmatig op, alleen zolang dit venster open is. Standaard uit.',
        'Interroge à intervalles réguliers, seulement tant que cette fenêtre est ouverte. Désactivé par défaut.',
        'Ptá se pravidelně, jen dokud je toto okno otevřené. Výchozí stav vypnuto.',
        'Odpytuje regularnie, tylko dopóki to okno jest otwarte. Domyślnie wyłączone.',
        'Consulta regularmente, só enquanto esta janela estiver aberta. Desligado por omissão.',
        'Interroga a intervalli regolari, solo finché questa finestra è aperta. Spento di fabbrica.',
        'Опрашивает регулярно, только пока это окно открыто. По умолчанию выключено.',
        'Опитує регулярно, лише поки це вікно відкрите. Типово вимкнено.',
        'Consulta con regularidad, solo mientras esta ventana esté abierta. Apagado de fábrica.',
    ),
    'rg_tw_discard': (
        'Verwirft die gesammelten, noch nicht gesendeten Schaltwünsche. Auf Funk geht dabei nichts hinaus.',
        'Drops the collected switch requests not sent yet. Nothing goes out on the air.',
        'Verwerpt de verzamelde, nog niet verzonden schakelverzoeken. Er gaat niets de lucht in.',
        'Abandonne les demandes de commutation collectées et pas encore envoyées. Rien ne part sur les ondes.',
        'Zahodí nasbírané, dosud neodeslané požadavky na spínání. Do éteru nic nejde.',
        'Odrzuca zebrane, jeszcze niewysłane żądania przełączenia. Nic nie idzie w eter.',
        'Descarta os pedidos de comutação recolhidos e ainda não enviados. Nada sai para o ar.',
        'Scarta le richieste di commutazione raccolte e non ancora inviate. Non esce nulla in aria.',
        'Отбрасывает собранные, ещё не отправленные запросы переключения. В эфир ничего не уходит.',
        'Відкидає зібрані, ще не надіслані запити перемикання. В ефір нічого не йде.',
        'Descarta las peticiones de conmutación reunidas y aún no enviadas. No sale nada al aire.',
    ),
    'rg_tw_pulse': (
        'Ein Puls am gewählten Pin, nur bis zur Grenze des Pi. Fragt vorher.',
        'A pulse on the chosen pin, only up to the limit of the Pi. Asks first.',
        'Een puls op de gekozen pin, alleen tot de grens van de Pi. Vraagt eerst.',
        'Une impulsion sur la broche choisie, seulement jusqu\'à la limite du Pi. Demande d\'abord.',
        'Puls na zvoleném pinu, jen do limitu Pi. Nejdřív se zeptá.',
        'Impuls na wybranym pinie, tylko do limitu Pi. Najpierw pyta.',
        'Um impulso no pino escolhido, só até ao limite do Pi. Pergunta antes.',
        'Un impulso sul pin scelto, solo fino al limite del Pi. Chiede prima.',
        'Импульс на выбранном пине, только в пределах ограничения Pi. Сначала спрашивает.',
        'Імпульс на вибраному піні, лише в межах обмеження Pi. Спершу питає.',
        'Un pulso en el pin elegido, solo hasta el límite del Pi. Pregunta antes.',
    ),
    'rg_tw_on_for': (
        'Ein für eine Zeit, nur bis zur Grenze des Pi; danach geht der Pin am Pi von selbst zurück. Fragt vorher.',
        'On for a time, only up to the limit of the Pi; then the pin goes back by itself at the Pi. Asks first.',
        'Aan voor een tijd, alleen tot de grens van de Pi; daarna gaat de pin op de Pi vanzelf terug. Vraagt eerst.',
        'Allumé pour un temps, seulement jusqu\'à la limite du Pi ; ensuite la broche revient d\'elle-même sur le Pi. '
        'Demande d\'abord.',
        'Zapnout na dobu, jen do limitu Pi; pak se pin na Pi vrátí sám. Nejdřív se zeptá.',
        'Włącz na czas, tylko do limitu Pi; potem pin na Pi sam wraca. Najpierw pyta.',
        'Ligado durante um tempo, só até ao limite do Pi; depois o pino volta sozinho no Pi. Pergunta antes.',
        'Acceso per un tempo, solo fino al limite del Pi; poi il pin torna da solo sul Pi. Chiede prima.',
        'Включить на время, только в пределах ограничения Pi; потом пин на Pi сам вернётся. Сначала спрашивает.',
        'Увімкнути на час, лише в межах обмеження Pi; потім пін на Pi сам повернеться. Спершу питає.',
        'Encendido durante un tiempo, solo hasta el límite del Pi; luego el pin vuelve solo en el Pi. Pregunta antes.',
    ),
}
