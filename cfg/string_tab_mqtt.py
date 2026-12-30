"""
Texts of the settings page "MQTT / Home Assistant" (R72 PRIO 107 step 6, N195; gui/settings/guiMqttSettings.py),
merged into cfg/string_tab.STR_TABLE.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, plus ESP (index 10).
Labels and help texts of the fields: DE/EN are those of cfg/schema/mqtt.py (a test keeps them equal); DE/EN written
by hand, the other languages translated by an AI agent; placeholders {} stay.
"""

STR_TABLE_MQTT = {
    # ------------------------------------------------------------------ page, inner tabs
    'mqtt_settings': (
        'MQTT / Home Assistant', 'MQTT / Home Assistant', 'MQTT / Home Assistant', 'MQTT / Home Assistant',
        'MQTT / Home Assistant', 'MQTT / Home Assistant', 'MQTT / Home Assistant', 'MQTT / Home Assistant',
        'MQTT / Home Assistant', 'MQTT / Home Assistant', 'MQTT / Home Assistant'),
    'mqtt_s_tab_conn': (
        'Verbindung', 'Connection', 'Verbinding', 'Connexion', 'Spojení', 'Połączenie', 'Ligação', 'Connessione',
        'Соединение', 'З’єднання', 'Conexión'),
    'mqtt_s_tab_ha': (
        'Home Assistant', 'Home Assistant', 'Home Assistant', 'Home Assistant', 'Home Assistant', 'Home Assistant',
        'Home Assistant', 'Home Assistant', 'Home Assistant', 'Home Assistant', 'Home Assistant'),
    'mqtt_s_tab_cmd': (
        'Befehle', 'Commands', 'Opdrachten', 'Commandes', 'Příkazy', 'Polecenia', 'Comandos', 'Comandi', 'Команды',
        'Команди', 'Comandos'),
    'mqtt_s_note': (
        'Einschalten (MQTT an, Befehle annehmen) geht nur am PoPT-Rechner, ausschalten auch aus der Fern-GUI. '
        'Änderungen gelten beim Speichern sofort.',
        'Switching on (MQTT on, accept commands) works only at the PoPT computer, switching off also from the '
        'remote GUI. Changes take effect at once when saved.',
        'Inschakelen (MQTT aan, opdrachten aannemen) kan alleen op de PoPT-computer, uitschakelen ook vanuit de '
        'GUI op afstand. Wijzigingen gelden direct bij het opslaan.',
        'L’activation (MQTT activé, accepter les commandes) ne se fait que sur l’ordinateur PoPT, la '
        'désactivation aussi depuis l’interface à distance. Les changements s’appliquent dès l’enregistrement.',
        'Zapnout (MQTT zapnuto, přijímat příkazy) lze jen na počítači PoPT, vypnout i ze vzdáleného GUI. Změny '
        'platí ihned po uložení.',
        'Włączyć (MQTT wł., przyjmuj polecenia) można tylko na komputerze PoPT, wyłączyć także ze zdalnego GUI. '
        'Zmiany obowiązują od razu po zapisaniu.',
        'Ligar (MQTT ligado, aceitar comandos) só no computador do PoPT, desligar também pela GUI remota. As '
        'alterações valem logo ao guardar.',
        'Attivare (MQTT attivo, accetta comandi) si può solo sul computer di PoPT, disattivare anche dalla GUI '
        'remota. Le modifiche valgono subito al salvataggio.',
        'Включить (MQTT вкл., принимать команды) можно только на компьютере PoPT, выключить — и из удалённого '
        'GUI. Изменения действуют сразу после сохранения.',
        'Увімкнути (MQTT увімк., приймати команди) можна лише на комп’ютері PoPT, вимкнути — і з віддаленого '
        'GUI. Зміни діють одразу після збереження.',
        'Activar (MQTT activado, aceptar comandos) solo en el ordenador de PoPT, desactivar también desde la GUI '
        'remota. Los cambios valen al guardar.'),
    'mqtt_s_remote': (
        'Fern-GUI: Was aus ist, lässt sich hier nicht einschalten.',
        'Remote GUI: what is off cannot be switched on here.',
        'GUI op afstand: wat uit staat, kan hier niet worden ingeschakeld.',
        'Interface à distance : ce qui est désactivé ne peut pas être activé ici.',
        'Vzdálené GUI: co je vypnuto, zde nelze zapnout.',
        'Zdalne GUI: tego, co wyłączone, nie można tu włączyć.',
        'GUI remota: o que está desligado não pode ser ligado aqui.',
        'GUI remota: ciò che è spento non si può attivare qui.',
        'Удалённый GUI: выключенное здесь включить нельзя.',
        'Віддалений GUI: вимкнене тут увімкнути не можна.',
        'GUI remota: lo que está apagado no se puede activar aquí.'),

    # R83: the notice on top when the core's Python has no (or too old) paho-mqtt - {} = the pip command
    'mqtt_s_paho_missing': (
        'paho-mqtt fehlt, MQTT kann nicht starten. Im venv des Kerns installieren: {}',
        'paho-mqtt is missing, MQTT cannot start. Install it in the core\'s venv: {}',
        'paho-mqtt ontbreekt, MQTT kan niet starten. Installeer het in de venv van de kern: {}',
        'paho-mqtt manque, MQTT ne peut pas démarrer. L’installer dans le venv du cœur : {}',
        'paho-mqtt chybí, MQTT nemůže spustit. Nainstalujte do venv jádra: {}',
        'Brak paho-mqtt, MQTT nie może wystartować. Zainstaluj w venv rdzenia: {}',
        'Falta o paho-mqtt, o MQTT não pode iniciar. Instale no venv do núcleo: {}',
        'Manca paho-mqtt, MQTT non può avviarsi. Installarlo nel venv del nucleo: {}',
        'Нет paho-mqtt, MQTT не может запуститься. Установите в venv ядра: {}',
        'Немає paho-mqtt, MQTT не може запуститися. Встановіть у venv ядра: {}',
        'Falta paho-mqtt, MQTT no puede iniciarse. Instálelo en el venv del núcleo: {}'),
    'mqtt_s_paho_old': (
        'paho-mqtt ist zu alt (mindestens 2.1), MQTT kann nicht starten. Im venv des Kerns erneuern: {}',
        'paho-mqtt is too old (2.1 at least), MQTT cannot start. Update it in the core\'s venv: {}',
        'paho-mqtt is te oud (minstens 2.1), MQTT kan niet starten. Vernieuw het in de venv van de kern: {}',
        'paho-mqtt est trop ancien (au moins 2.1), MQTT ne peut pas démarrer. Le mettre à jour dans le venv du cœur : {}',
        'paho-mqtt je příliš starý (alespoň 2.1), MQTT nemůže spustit. Aktualizujte ve venv jádra: {}',
        'paho-mqtt jest za stary (co najmniej 2.1), MQTT nie może wystartować. Zaktualizuj w venv rdzenia: {}',
        'O paho-mqtt é antigo demais (pelo menos 2.1), o MQTT não pode iniciar. Atualize no venv do núcleo: {}',
        'paho-mqtt è troppo vecchio (almeno 2.1), MQTT non può avviarsi. Aggiornarlo nel venv del nucleo: {}',
        'paho-mqtt слишком старый (нужен 2.1+), MQTT не может запуститься. Обновите в venv ядра: {}',
        'paho-mqtt застарий (потрібен 2.1+), MQTT не може запуститися. Оновіть у venv ядра: {}',
        'paho-mqtt es demasiado antiguo (al menos 2.1), MQTT no puede iniciarse. Actualícelo en el venv del núcleo: {}'),

    # ------------------------------------------------------------------ field labels (DE/EN = cfg/schema/mqtt.py)
    'mqtt_s_enabled': (
        'MQTT an', 'MQTT on', 'MQTT aan', 'MQTT activé', 'MQTT zapnuto', 'MQTT włączone', 'MQTT ligado',
        'MQTT attivo', 'MQTT вкл.', 'MQTT увімк.', 'MQTT activado'),
    'mqtt_s_host': (
        'Broker', 'Broker', 'Broker', 'Broker', 'Broker', 'Broker', 'Broker', 'Broker', 'Брокер', 'Брокер',
        'Bróker'),
    'mqtt_s_port': (
        'Port', 'Port', 'Poort', 'Port', 'Port', 'Port', 'Porta', 'Porta', 'Порт', 'Порт', 'Puerto'),
    'mqtt_s_tls': (
        'TLS', 'TLS', 'TLS', 'TLS', 'TLS', 'TLS', 'TLS', 'TLS', 'TLS', 'TLS', 'TLS'),
    'mqtt_s_tls_ca': (
        'CA-Datei', 'CA file', 'CA-bestand', 'Fichier CA', 'Soubor CA', 'Plik CA', 'Ficheiro CA', 'File CA',
        'Файл CA', 'Файл CA', 'Archivo CA'),
    'mqtt_s_user': (
        'Benutzer', 'User', 'Gebruiker', 'Utilisateur', 'Uživatel', 'Użytkownik', 'Utilizador', 'Utente',
        'Пользователь', 'Користувач', 'Usuario'),
    'mqtt_s_mqtt_pass': (
        'Passwort', 'Password', 'Wachtwoord', 'Mot de passe', 'Heslo', 'Hasło', 'Palavra-passe', 'Password',
        'Пароль', 'Пароль', 'Contraseña'),
    'mqtt_s_client_id': (
        'Client-ID', 'Client ID', 'Client-ID', 'ID client', 'ID klienta', 'ID klienta', 'ID do cliente',
        'ID client', 'ID клиента', 'ID клієнта', 'ID de cliente'),
    'mqtt_s_prefix': (
        'Topic-Präfix', 'Topic prefix', 'Topic-prefix', 'Préfixe des topics', 'Prefix topiků', 'Prefiks tematów',
        'Prefixo dos tópicos', 'Prefisso topic', 'Префикс топиков', 'Префікс топіків', 'Prefijo de topics'),
    'mqtt_s_discovery': (
        'Discovery an', 'Discovery on', 'Discovery aan', 'Discovery activé', 'Discovery zapnuto',
        'Discovery włączone', 'Discovery ligado', 'Discovery attivo', 'Discovery вкл.', 'Discovery увімк.',
        'Discovery activado'),
    'mqtt_s_discovery_prefix': (
        'Discovery-Präfix', 'Discovery prefix', 'Discovery-prefix', 'Préfixe discovery', 'Prefix discovery',
        'Prefiks discovery', 'Prefixo discovery', 'Prefisso discovery', 'Префикс discovery', 'Префікс discovery',
        'Prefijo discovery'),
    'mqtt_s_publish_interval_s': (
        'Intervall', 'Interval', 'Interval', 'Intervalle', 'Interval', 'Interwał', 'Intervalo', 'Intervallo',
        'Интервал', 'Інтервал', 'Intervalo'),
    'mqtt_s_commands': (
        'Befehle annehmen', 'Accept commands', 'Opdrachten aannemen', 'Accepter les commandes',
        'Přijímat příkazy', 'Przyjmuj polecenia', 'Aceitar comandos', 'Accetta comandi', 'Принимать команды',
        'Приймати команди', 'Aceptar comandos'),
    'mqtt_s_entities_status': (
        'Status', 'Status', 'Status', 'État', 'Stav', 'Status', 'Estado', 'Stato', 'Статус', 'Статус', 'Estado'),
    'mqtt_s_entities_ports': (
        'Ports', 'Ports', 'Poorten', 'Ports', 'Porty', 'Porty', 'Portas', 'Porte', 'Порты', 'Порти', 'Puertos'),
    'mqtt_s_entities_stations': (
        'Stationen', 'Stations', 'Stations', 'Stations', 'Stanice', 'Stacje', 'Estações', 'Stazioni', 'Станции',
        'Станції', 'Estaciones'),
    'mqtt_s_entities_sensors': (
        'Sensoren', 'Sensors', 'Sensoren', 'Capteurs', 'Senzory', 'Czujniki', 'Sensores', 'Sensori', 'Датчики',
        'Датчики', 'Sensores'),
    'mqtt_s_entities_gpio_in': (
        'GPIO-Eingänge', 'GPIO inputs', 'GPIO-ingangen', 'Entrées GPIO', 'Vstupy GPIO', 'Wejścia GPIO',
        'Entradas GPIO', 'Ingressi GPIO', 'Входы GPIO', 'Входи GPIO', 'Entradas GPIO'),
    'mqtt_s_entities_gpio_out': (
        'GPIO-Ausgänge (Schalter)', 'GPIO outputs (switches)', 'GPIO-uitgangen (schakelaars)',
        'Sorties GPIO (interrupteurs)', 'Výstupy GPIO (spínače)', 'Wyjścia GPIO (przełączniki)',
        'Saídas GPIO (interruptores)', 'Uscite GPIO (interruttori)', 'Выходы GPIO (выключатели)',
        'Виходи GPIO (вимикачі)', 'Salidas GPIO (interruptores)'),
    'mqtt_s_entities_alarms': (
        'Alarme', 'Alarms', 'Alarmen', 'Alarmes', 'Alarmy', 'Alarmy', 'Alarmes', 'Allarmi', 'Тревоги', 'Тривоги',
        'Alarmas'),
    'mqtt_s_entities_notify': (
        'Nachricht an den Sysop', 'Message to the sysop', 'Bericht aan de sysop', 'Message au sysop',
        'Zpráva sysopovi', 'Wiadomość do sysopa', 'Mensagem ao sysop', 'Messaggio al sysop',
        'Сообщение сисопу', 'Повідомлення сисопу', 'Mensaje al sysop'),

    # ------------------------------------------------------------------ help texts (DE/EN = cfg/schema/mqtt.py)
    'mqtt_s_enabled_help': (
        'Verbindet PoPT mit einem MQTT-Broker. Braucht paho-mqtt 2.1. Ab Werk aus.',
        'Connects PoPT to an MQTT broker. Needs paho-mqtt 2.1. Off by default.',
        'Verbindt PoPT met een MQTT-broker. Vereist paho-mqtt 2.1. Standaard uit.',
        'Relie PoPT à un broker MQTT. Nécessite paho-mqtt 2.1. Désactivé par défaut.',
        'Připojí PoPT k brokeru MQTT. Potřebuje paho-mqtt 2.1. Ve výchozím stavu vypnuto.',
        'Łączy PoPT z brokerem MQTT. Wymaga paho-mqtt 2.1. Domyślnie wyłączone.',
        'Liga o PoPT a um broker MQTT. Precisa de paho-mqtt 2.1. Desligado de fábrica.',
        'Collega PoPT a un broker MQTT. Richiede paho-mqtt 2.1. Spento di fabbrica.',
        'Подключает PoPT к брокеру MQTT. Нужен paho-mqtt 2.1. По умолчанию выключено.',
        'Під’єднує PoPT до брокера MQTT. Потрібен paho-mqtt 2.1. Типово вимкнено.',
        'Conecta PoPT a un bróker MQTT. Necesita paho-mqtt 2.1. Apagado de fábrica.'),
    'mqtt_s_host_help': (
        'Name oder IP-Adresse des Brokers.', 'Name or IP address of the broker.',
        'Naam of IP-adres van de broker.', 'Nom ou adresse IP du broker.', 'Název nebo IP adresa brokeru.',
        'Nazwa lub adres IP brokera.', 'Nome ou endereço IP do broker.', 'Nome o indirizzo IP del broker.',
        'Имя или IP-адрес брокера.', 'Ім’я або IP-адреса брокера.', 'Nombre o dirección IP del bróker.'),
    'mqtt_s_port_help': (
        '1883 ohne, 8883 mit TLS.', '1883 without, 8883 with TLS.', '1883 zonder, 8883 met TLS.',
        '1883 sans, 8883 avec TLS.', '1883 bez, 8883 s TLS.', '1883 bez, 8883 z TLS.', '1883 sem, 8883 com TLS.',
        '1883 senza, 8883 con TLS.', '1883 без, 8883 с TLS.', '1883 без, 8883 з TLS.', '1883 sin, 8883 con TLS.'),
    'mqtt_s_tls_help': (
        'Verschlüsselt; das Zertifikat des Brokers wird immer geprüft, samt Name. Ohne TLS gehen Passwort und '
        'Daten im Klartext durchs Netz.',
        'Encrypted; the certificate of the broker is always checked, with its name. Without TLS password and data '
        'go through the network in plain text.',
        'Versleuteld; het certificaat van de broker wordt altijd gecontroleerd, met de naam. Zonder TLS gaan '
        'wachtwoord en gegevens als platte tekst over het net.',
        'Chiffré ; le certificat du broker est toujours vérifié, nom compris. Sans TLS, mot de passe et données '
        'circulent en clair sur le réseau.',
        'Šifrováno; certifikát brokeru se vždy ověřuje i s názvem. Bez TLS jdou heslo a data sítí jako prostý '
        'text.',
        'Szyfrowane; certyfikat brokera jest zawsze sprawdzany, wraz z nazwą. Bez TLS hasło i dane idą przez sieć '
        'otwartym tekstem.',
        'Cifrado; o certificado do broker é sempre verificado, com o nome. Sem TLS a palavra-passe e os dados '
        'passam pela rede em texto simples.',
        'Cifrato; il certificato del broker è sempre verificato, nome compreso. Senza TLS password e dati '
        'passano in chiaro sulla rete.',
        'Шифрование; сертификат брокера проверяется всегда, вместе с именем. Без TLS пароль и данные идут по сети '
        'открытым текстом.',
        'Шифрування; сертифікат брокера перевіряється завжди, разом з ім’ям. Без TLS пароль і дані йдуть мережею '
        'відкритим текстом.',
        'Cifrado; el certificado del bróker se comprueba siempre, con su nombre. Sin TLS la contraseña y los datos '
        'van por la red en texto plano.'),
    # GUI-2>KOORDINATION-246 R5: remote GUI - the step-up and the CA file (a path: only with system access)
    'mqtt_s_remote_net': (
        'Broker, TLS und Zugang ändern verlangt Step-up (wenn an); die CA-Datei nur mit Systemzugriff.',
        'Changing broker, TLS or access needs step-up (if on); the CA file only with system access.',
        'Broker, TLS en toegang wijzigen vraagt step-up (indien aan); het CA-bestand alleen met systeemtoegang.',
        'Changer broker, TLS ou accès demande le step-up (si actif) ; le fichier CA seulement avec accès système.',
        'Změna brokeru, TLS a přístupu chce step-up (je-li zapnut); soubor CA jen se systémovým přístupem.',
        'Zmiana brokera, TLS i dostępu wymaga step-up (gdy włączony); plik CA tylko z dostępem systemowym.',
        'Mudar broker, TLS e acesso pede step-up (se ligado); o ficheiro CA só com acesso ao sistema.',
        'Cambiare broker, TLS e accesso chiede lo step-up (se attivo); il file CA solo con accesso al sistema.',
        'Смена брокера, TLS и доступа требует step-up (если включён); файл CA только с системным доступом.',
        'Зміна брокера, TLS і доступу потребує step-up (якщо ввімкнено); файл CA лише із системним доступом.',
        'Cambiar bróker, TLS y acceso pide step-up (si está activo); el archivo CA solo con acceso al sistema.'),
    'mqtt_s_tls_ca_remote': (
        'Fern-GUI: nur mit Systemzugriff (Einstellungen › Dienste › Fern-GUI).',
        'Remote GUI: only with system access (Settings › Services › Remote GUI).',
        'GUI op afstand: alleen met systeemtoegang (Instellingen › Diensten › Fern-GUI).',
        'Interface à distance : seulement avec accès système (Réglages › Services › GUI à distance).',
        'Vzdálené GUI: jen se systémovým přístupem (Nastavení › Služby › Vzdálené GUI).',
        'Zdalne GUI: tylko z dostępem systemowym (Ustawienia › Usługi › Zdalne GUI).',
        'GUI remota: só com acesso ao sistema (Definições › Serviços › GUI remota).',
        'GUI remota: solo con accesso al sistema (Impostazioni › Servizi › GUI remota).',
        'Удалённый GUI: только с системным доступом (Настройки › Службы › Удалённый GUI).',
        'Віддалений GUI: лише із системним доступом (Налаштування › Служби › Віддалений GUI).',
        'GUI remota: solo con acceso al sistema (Ajustes › Servicios › GUI remota).'),
    # GUI-2>KOORDINATION-246 H3: tooltips of user, password and discovery prefix
    'mqtt_s_user_help': (
        'Benutzername am Broker; leer = ohne Anmeldung. Ohne TLS geht er im Klartext durchs Netz.',
        'User name at the broker; empty = no login. Without TLS it goes through the network in plain text.',
        'Gebruikersnaam bij de broker; leeg = zonder aanmelding. Zonder TLS gaat hij als platte tekst over het net.',
        'Nom d’utilisateur sur le broker ; vide = sans connexion. Sans TLS il circule en clair sur le réseau.',
        'Uživatelské jméno u brokeru; prázdné = bez přihlášení. Bez TLS jde sítí jako prostý text.',
        'Nazwa użytkownika w brokerze; puste = bez logowania. Bez TLS idzie przez sieć otwartym tekstem.',
        'Nome de utilizador no broker; vazio = sem autenticação. Sem TLS passa pela rede em texto simples.',
        'Nome utente sul broker; vuoto = senza accesso. Senza TLS passa in chiaro nella rete.',
        'Имя пользователя на брокере; пусто = без входа. Без TLS идёт по сети открытым текстом.',
        'Імʼя користувача на брокері; порожньо = без входу. Без TLS іде мережею відкритим текстом.',
        'Nombre de usuario en el bróker; vacío = sin inicio de sesión. Sin TLS va por la red en texto claro.'),
    'mqtt_s_mqtt_pass_help': (
        'Passwort am Broker: wird nie angezeigt, nur „gesetzt“; „Ändern …“ fragt verdeckt. Ein eigenes Passwort '
        'nur für MQTT vergeben.',
        'Password at the broker: never shown, only "set"; "Change …" asks hidden. Give MQTT a password of its own.',
        'Wachtwoord bij de broker: nooit getoond, alleen "ingesteld"; "Wijzigen …" vraagt verborgen. Geef MQTT een '
        'eigen wachtwoord.',
        'Mot de passe du broker : jamais affiché, seulement « défini » ; « Modifier … » le demande masqué. Donner '
        'à MQTT un mot de passe à part.',
        'Heslo u brokeru: nikdy se nezobrazí, jen „nastaveno“; „Změnit …“ se ptá skrytě. Dát MQTT vlastní heslo.',
        'Hasło w brokerze: nigdy nie jest pokazywane, tylko „ustawione”; „Zmień …” pyta ukrycie. Nadać MQTT '
        'własne hasło.',
        'Palavra-passe do broker: nunca mostrada, só «definida»; «Alterar …» pede-a oculta. Dar ao MQTT uma '
        'palavra-passe própria.',
        'Password del broker: mai mostrata, solo «impostata»; «Cambia …» la chiede nascosta. Dare a MQTT una '
        'password propria.',
        'Пароль брокера: никогда не показывается, только «задан»; «Изменить …» спрашивает скрыто. Дать MQTT '
        'собственный пароль.',
        'Пароль брокера: ніколи не показується, лише «задано»; «Змінити …» питає приховано. Дати MQTT власний '
        'пароль.',
        'Contraseña del bróker: nunca se muestra, solo «definida»; «Cambiar …» la pide oculta. Dar a MQTT una '
        'contraseña propia.'),
    'mqtt_s_discovery_prefix_help': (
        'Topic-Anfang, unter dem Home Assistant die Geräte sucht; ab Werk homeassistant. Nur ändern, wenn Home '
        'Assistant anders eingestellt ist.',
        'Topic start under which Home Assistant looks for devices; default homeassistant. Change it only if Home '
        'Assistant is set up differently.',
        'Topicbegin waaronder Home Assistant apparaten zoekt; standaard homeassistant. Alleen wijzigen als Home '
        'Assistant anders is ingesteld.',
        'Début de topic sous lequel Home Assistant cherche les appareils ; par défaut homeassistant. À changer '
        'seulement si Home Assistant est réglé autrement.',
        'Začátek topiku, pod kterým Home Assistant hledá zařízení; výchozí homeassistant. Měnit jen, je-li Home '
        'Assistant nastaven jinak.',
        'Początek tematu, pod którym Home Assistant szuka urządzeń; domyślnie homeassistant. Zmieniać tylko, gdy '
        'Home Assistant jest ustawiony inaczej.',
        'Início do tópico em que o Home Assistant procura dispositivos; por omissão homeassistant. Só mudar se o '
        'Home Assistant estiver configurado de outra forma.',
        'Inizio del topic sotto cui Home Assistant cerca i dispositivi; predefinito homeassistant. Cambiarlo solo '
        'se Home Assistant è impostato diversamente.',
        'Начало топика, под которым Home Assistant ищет устройства; по умолчанию homeassistant. Менять, только '
        'если Home Assistant настроен иначе.',
        'Початок топіка, під яким Home Assistant шукає пристрої; типово homeassistant. Змінювати, лише якщо Home '
        'Assistant налаштовано інакше.',
        'Inicio del topic bajo el que Home Assistant busca dispositivos; por defecto homeassistant. Cambiarlo solo '
        'si Home Assistant está configurado de otra forma.'),
    'mqtt_s_tls_ca_help': (
        'Eigene CA für den Broker; leer = die CAs des Systems.', 'Own CA for the broker; empty = the CAs of the '
        'system.',
        'Eigen CA voor de broker; leeg = de CA’s van het systeem.',
        'CA propre pour le broker ; vide = les CA du système.',
        'Vlastní CA pro broker; prázdné = CA systému.',
        'Własne CA dla brokera; puste = CA systemu.',
        'CA própria para o broker; vazio = as CA do sistema.',
        'CA propria per il broker; vuoto = le CA del sistema.',
        'Собственный CA для брокера; пусто = CA системы.',
        'Власний CA для брокера; порожньо = CA системи.',
        'CA propia para el bróker; vacío = las CA del sistema.'),
    'mqtt_s_client_id_help': (
        'Leer = popt-<Rufzeichen>-<Zufall>, einmal erzeugt. Höchstens 23 Zeichen.',
        'Empty = popt-<call>-<random>, made once. At most 23 characters.',
        'Leeg = popt-<roepnaam>-<toeval>, eenmaal gemaakt. Hoogstens 23 tekens.',
        'Vide = popt-<indicatif>-<aléatoire>, créé une fois. 23 caractères au plus.',
        'Prázdné = popt-<značka>-<náhoda>, vytvoří se jednou. Nejvýše 23 znaků.',
        'Puste = popt-<znak>-<losowe>, tworzone raz. Najwyżej 23 znaki.',
        'Vazio = popt-<indicativo>-<aleatório>, criado uma vez. No máximo 23 caracteres.',
        'Vuoto = popt-<nominativo>-<casuale>, creato una volta. Al massimo 23 caratteri.',
        'Пусто = popt-<позывной>-<случайное>, создаётся один раз. Не более 23 символов.',
        'Порожньо = popt-<позивний>-<випадкове>, створюється один раз. Не більше 23 символів.',
        'Vacío = popt-<indicativo>-<aleatorio>, creado una vez. Como máximo 23 caracteres.'),
    'mqtt_s_prefix_help': (
        'Leer = popt/<Rufzeichen>. Zwei PoPT am selben Broker brauchen verschiedene Präfixe.',
        'Empty = popt/<call>. Two PoPT at the same broker need different prefixes.',
        'Leeg = popt/<roepnaam>. Twee PoPT aan dezelfde broker hebben verschillende prefixen nodig.',
        'Vide = popt/<indicatif>. Deux PoPT sur le même broker ont besoin de préfixes différents.',
        'Prázdné = popt/<značka>. Dva PoPT u stejného brokeru potřebují různé prefixy.',
        'Puste = popt/<znak>. Dwa PoPT przy tym samym brokerze potrzebują różnych prefiksów.',
        'Vazio = popt/<indicativo>. Dois PoPT no mesmo broker precisam de prefixos diferentes.',
        'Vuoto = popt/<nominativo>. Due PoPT sullo stesso broker hanno bisogno di prefissi diversi.',
        'Пусто = popt/<позывной>. Двум PoPT на одном брокере нужны разные префиксы.',
        'Порожньо = popt/<позивний>. Двом PoPT на одному брокері потрібні різні префікси.',
        'Vacío = popt/<indicativo>. Dos PoPT en el mismo bróker necesitan prefijos distintos.'),
    'mqtt_s_discovery_help': (
        'Meldet die Entitäten bei Home Assistant an und räumt sie beim Abschalten wieder ab.',
        'Announces the entities to Home Assistant and removes them again when switched off.',
        'Meldt de entiteiten aan bij Home Assistant en ruimt ze bij uitschakelen weer op.',
        'Annonce les entités à Home Assistant et les retire à la désactivation.',
        'Přihlásí entity v Home Assistant a při vypnutí je zase odstraní.',
        'Zgłasza encje w Home Assistant i usuwa je po wyłączeniu.',
        'Anuncia as entidades ao Home Assistant e remove-as ao desligar.',
        'Annuncia le entità a Home Assistant e le rimuove allo spegnimento.',
        'Регистрирует сущности в Home Assistant и убирает их при выключении.',
        'Реєструє сутності в Home Assistant і прибирає їх під час вимкнення.',
        'Anuncia las entidades a Home Assistant y las retira al apagar.'),
    'mqtt_s_publish_interval_s_help': (
        'Zustände höchstens so oft; Änderungen von Ports, GPIO und Alarmen sofort.',
        'States at most this often; changes of ports, GPIO and alarms at once.',
        'Toestanden hoogstens zo vaak; wijzigingen van poorten, GPIO en alarmen meteen.',
        'États au plus aussi souvent ; changements de ports, GPIO et alarmes immédiatement.',
        'Stavy nejvýše takto často; změny portů, GPIO a alarmů ihned.',
        'Stany najwyżej tak często; zmiany portów, GPIO i alarmów od razu.',
        'Estados no máximo com esta frequência; alterações de portas, GPIO e alarmes de imediato.',
        'Stati al massimo così spesso; cambi di porte, GPIO e allarmi subito.',
        'Состояния не чаще этого; изменения портов, GPIO и тревог — сразу.',
        'Стани не частіше за це; зміни портів, GPIO і тривог — одразу.',
        'Estados como mucho con esta frecuencia; cambios de puertos, GPIO y alarmas al momento.'),
    'mqtt_s_commands_help': (
        'Wer Zugang zum Broker hat, kann diese Aktionen auslösen. Nur am PoPT-Rechner einschaltbar.',
        'Whoever has access to the broker can trigger these actions. Can be switched on only at the PoPT computer.',
        'Wie toegang tot de broker heeft, kan deze acties starten. Alleen op de PoPT-computer in te schakelen.',
        'Quiconque a accès au broker peut déclencher ces actions. Activable uniquement sur l’ordinateur PoPT.',
        'Kdo má přístup k brokeru, může tyto akce spustit. Zapnout lze jen na počítači PoPT.',
        'Kto ma dostęp do brokera, może wywołać te akcje. Włączyć można tylko na komputerze PoPT.',
        'Quem tem acesso ao broker pode desencadear estas ações. Só se liga no computador do PoPT.',
        'Chi ha accesso al broker può avviare queste azioni. Attivabile solo sul computer di PoPT.',
        'Кто имеет доступ к брокеру, может запускать эти действия. Включается только на компьютере PoPT.',
        'Хто має доступ до брокера, може запускати ці дії. Вмикається лише на комп’ютері PoPT.',
        'Quien tenga acceso al bróker puede lanzar estas acciones. Solo se activa en el ordenador de PoPT.'),
    'mqtt_s_entities_status_help': (
        'Verfügbarkeit, Version, Laufzeit, Zahl der Verbindungen.',
        'Availability, version, uptime, number of connections.',
        'Beschikbaarheid, versie, looptijd, aantal verbindingen.',
        'Disponibilité, version, durée de fonctionnement, nombre de connexions.',
        'Dostupnost, verze, doba běhu, počet spojení.',
        'Dostępność, wersja, czas pracy, liczba połączeń.',
        'Disponibilidade, versão, tempo de execução, número de ligações.',
        'Disponibilità, versione, tempo di attività, numero di connessioni.',
        'Доступность, версия, время работы, число соединений.',
        'Доступність, версія, час роботи, кількість з’єднань.',
        'Disponibilidad, versión, tiempo en marcha, número de conexiones.'),
    'mqtt_s_entities_ports_help': (
        'Je Port: läuft oder nicht, Verbindungen. Ohne Adressen.',
        'Per port: running or not, connections. No addresses.',
        'Per poort: draait of niet, verbindingen. Zonder adressen.',
        'Par port : actif ou non, connexions. Sans adresses.',
        'Za port: běží nebo ne, spojení. Bez adres.',
        'Na port: działa czy nie, połączenia. Bez adresów.',
        'Por porta: a funcionar ou não, ligações. Sem endereços.',
        'Per porta: attiva o no, connessioni. Senza indirizzi.',
        'По порту: работает или нет, соединения. Без адресов.',
        'По порту: працює чи ні, з’єднання. Без адрес.',
        'Por puerto: funciona o no, conexiones. Sin direcciones.'),
    'mqtt_s_entities_stations_help': (
        'Je eigene Station: mit wem verbunden. Calls anderer Stationen gehen dann an den Broker.',
        'Per own station: connected to whom. Calls of other stations then go to the broker.',
        'Per eigen station: met wie verbonden. Roepnamen van andere stations gaan dan naar de broker.',
        'Par station propre : connectée à qui. Les indicatifs d’autres stations vont alors au broker.',
        'Za vlastní stanici: s kým je spojena. Značky jiných stanic pak jdou na broker.',
        'Na własną stację: z kim połączona. Znaki innych stacji trafiają wtedy do brokera.',
        'Por estação própria: ligada a quem. Os indicativos de outras estações vão então para o broker.',
        'Per stazione propria: collegata con chi. I nominativi di altre stazioni vanno allora al broker.',
        'По своей станции: с кем соединена. Позывные других станций тогда уходят на брокер.',
        'По своїй станції: з ким з’єднана. Позивні інших станцій тоді йдуть на брокер.',
        'Por estación propia: conectada con quién. Los indicativos de otras estaciones van entonces al bróker.'),
    'mqtt_s_entities_sensors_help': (
        '1-Wire, BME280 und Systemwerte.', '1-Wire, BME280 and system values.', '1-Wire, BME280 en systeemwaarden.',
        '1-Wire, BME280 et valeurs système.', '1-Wire, BME280 a systémové hodnoty.',
        '1-Wire, BME280 i wartości systemowe.', '1-Wire, BME280 e valores do sistema.',
        '1-Wire, BME280 e valori di sistema.', '1-Wire, BME280 и системные значения.',
        '1-Wire, BME280 і системні значення.', '1-Wire, BME280 y valores del sistema.'),
    'mqtt_s_entities_gpio_in_help': (
        'Die eingerichteten GPIO-Eingänge.', 'The set up GPIO inputs.', 'De ingestelde GPIO-ingangen.',
        'Les entrées GPIO configurées.', 'Nastavené vstupy GPIO.', 'Skonfigurowane wejścia GPIO.',
        'As entradas GPIO configuradas.', 'Gli ingressi GPIO configurati.', 'Настроенные входы GPIO.',
        'Налаштовані входи GPIO.', 'Las entradas GPIO configuradas.'),
    'mqtt_s_entities_gpio_out_help': (
        'Nur Ausgänge, die je Pin für MQTT freigegeben sind.', 'Only outputs released for MQTT per pin.',
        'Alleen uitgangen die per pin voor MQTT zijn vrijgegeven.',
        'Seulement les sorties autorisées pour MQTT par broche.',
        'Jen výstupy uvolněné pro MQTT u každého pinu.',
        'Tylko wyjścia zwolnione dla MQTT na danym pinie.',
        'Só saídas libertadas para MQTT por pino.',
        'Solo uscite abilitate per MQTT su ogni pin.',
        'Только выходы, разрешённые для MQTT на каждом пине.',
        'Лише виходи, дозволені для MQTT на кожному піні.',
        'Solo salidas liberadas para MQTT en cada pin.'),
    'mqtt_s_entities_alarms_help': (
        'Die Alarmausgänge und die Zahl offener Security-Hinweise.',
        'The alarm outputs and the number of open security notices.',
        'De alarmuitgangen en het aantal open securitymeldingen.',
        'Les sorties d’alarme et le nombre d’avis de sécurité ouverts.',
        'Výstupy alarmů a počet otevřených bezpečnostních upozornění.',
        'Wyjścia alarmowe i liczba otwartych powiadomień bezpieczeństwa.',
        'As saídas de alarme e o número de avisos de segurança abertos.',
        'Le uscite di allarme e il numero di avvisi di sicurezza aperti.',
        'Выходы тревог и число открытых уведомлений безопасности.',
        'Виходи тривог і кількість відкритих сповіщень безпеки.',
        'Las salidas de alarma y el número de avisos de seguridad abiertos.'),
    'mqtt_s_entities_notify_help': (
        'Home Assistant schreibt einen Text ins Sysop-Fenster, markiert mit „MQTT:“.',
        'Home Assistant writes a text into the sysop window, marked "MQTT:".',
        'Home Assistant schrijft een tekst in het sysopvenster, gemarkeerd met „MQTT:”.',
        'Home Assistant écrit un texte dans la fenêtre du sysop, marqué « MQTT: ».',
        'Home Assistant zapíše text do okna sysopa, označený „MQTT:“.',
        'Home Assistant pisze tekst w oknie sysopa, oznaczony „MQTT:”.',
        'O Home Assistant escreve um texto na janela do sysop, marcado “MQTT:”.',
        'Home Assistant scrive un testo nella finestra del sysop, marcato «MQTT:».',
        'Home Assistant пишет текст в окно сисопа с пометкой «MQTT:».',
        'Home Assistant пише текст у вікно сисопа з позначкою «MQTT:».',
        'Home Assistant escribe un texto en la ventana del sysop, marcado «MQTT:».'),

    # ------------------------------------------------------------------ password (never shown)
    'mqtt_s_pass_set': (
        'gesetzt', 'set', 'ingesteld', 'défini', 'nastaveno', 'ustawione', 'definida', 'impostata', 'задан',
        'задано', 'definida'),
    'mqtt_s_pass_unset': (
        'nicht gesetzt', 'not set', 'niet ingesteld', 'non défini', 'nenastaveno', 'nieustawione', 'não definida',
        'non impostata', 'не задан', 'не задано', 'no definida'),
    'mqtt_s_pass_new': (
        'neu (beim Speichern)', 'new (on saving)', 'nieuw (bij opslaan)', 'nouveau (à l’enregistrement)',
        'nové (při uložení)', 'nowe (przy zapisie)', 'nova (ao guardar)', 'nuova (al salvataggio)',
        'новый (при сохранении)', 'нове (під час збереження)', 'nueva (al guardar)'),
    'mqtt_s_pass_gone': (
        'wird gelöscht (beim Speichern)', 'removed (on saving)', 'wordt gewist (bij opslaan)',
        'supprimé (à l’enregistrement)', 'bude smazáno (při uložení)', 'zostanie usunięte (przy zapisie)',
        'será apagada (ao guardar)', 'verrà cancellata (al salvataggio)', 'будет удалён (при сохранении)',
        'буде видалено (під час збереження)', 'se borrará (al guardar)'),
    'mqtt_s_pass_change': (
        'Ändern …', 'Change …', 'Wijzigen …', 'Modifier …', 'Změnit …', 'Zmień …', 'Alterar …', 'Cambia …',
        'Изменить …', 'Змінити …', 'Cambiar …'),
    'mqtt_s_pass_delete': (
        'Löschen', 'Delete', 'Wissen', 'Supprimer', 'Smazat', 'Usuń', 'Apagar', 'Cancella', 'Удалить',
        'Видалити', 'Borrar'),
    'mqtt_s_pass_prompt': (
        'Neues Passwort für den Broker:', 'New password for the broker:', 'Nieuw wachtwoord voor de broker:',
        'Nouveau mot de passe du broker :', 'Nové heslo pro broker:', 'Nowe hasło do brokera:',
        'Nova palavra-passe do broker:', 'Nuova password del broker:', 'Новый пароль брокера:',
        'Новий пароль брокера:', 'Nueva contraseña del bróker:'),
    'mqtt_s_pass_delete_confirm': (
        'Das Passwort für den Broker beim Speichern löschen?', 'Delete the password for the broker on saving?',
        'Het wachtwoord voor de broker bij opslaan wissen?',
        'Supprimer le mot de passe du broker à l’enregistrement ?',
        'Smazat heslo pro broker při uložení?', 'Usunąć hasło do brokera przy zapisie?',
        'Apagar a palavra-passe do broker ao guardar?', 'Cancellare la password del broker al salvataggio?',
        'Удалить пароль брокера при сохранении?', 'Видалити пароль брокера під час збереження?',
        '¿Borrar la contraseña del bróker al guardar?'),

    # ------------------------------------------------------------------ hints and questions
    'mqtt_s_plain_warn': (
        'Ohne TLS gehen Benutzer und Passwort im Klartext durchs Netz.',
        'Without TLS user and password go through the network in plain text.',
        'Zonder TLS gaan gebruiker en wachtwoord als platte tekst over het net.',
        'Sans TLS, utilisateur et mot de passe circulent en clair sur le réseau.',
        'Bez TLS jdou uživatel a heslo sítí jako prostý text.',
        'Bez TLS użytkownik i hasło idą przez sieć otwartym tekstem.',
        'Sem TLS o utilizador e a palavra-passe passam pela rede em texto simples.',
        'Senza TLS utente e password passano in chiaro sulla rete.',
        'Без TLS пользователь и пароль идут по сети открытым текстом.',
        'Без TLS користувач і пароль ідуть мережею відкритим текстом.',
        'Sin TLS el usuario y la contraseña van por la red en texto plano.'),
    'mqtt_s_prefix_now': (
        'Präfix in Gebrauch: {}', 'Prefix in use: {}', 'Prefix in gebruik: {}', 'Préfixe utilisé : {}',
        'Používaný prefix: {}', 'Używany prefiks: {}', 'Prefixo em uso: {}', 'Prefisso in uso: {}',
        'Используемый префикс: {}', 'Префікс у вжитку: {}', 'Prefijo en uso: {}'),
    'mqtt_s_entities': (
        'Was gemeldet wird', 'What is published', 'Wat wordt gemeld', 'Ce qui est publié', 'Co se hlásí',
        'Co jest publikowane', 'O que é publicado', 'Cosa viene pubblicato', 'Что публикуется',
        'Що публікується', 'Qué se publica'),
    'mqtt_s_cmd_what': (
        'Angenommen werden nur: GPIO-Ausgänge, die je Pin für MQTT freigegeben sind (Einstellungen > GPIO), und '
        'eine Nachricht ins Sysop-Fenster (Gruppe „Nachricht an den Sysop“). Jeder Befehl geht ins Security-Log.',
        'Only these are taken: GPIO outputs released for MQTT per pin (Settings > GPIO) and a message into the '
        'sysop window (group "Message to the sysop"). Every command goes into the security log.',
        'Alleen dit wordt aangenomen: GPIO-uitgangen die per pin voor MQTT zijn vrijgegeven (Instellingen > GPIO) '
        'en een bericht in het sysopvenster (groep „Bericht aan de sysop”). Elke opdracht gaat in het '
        'securitylog.',
        'Seuls sont acceptés : les sorties GPIO autorisées pour MQTT par broche (Paramètres > GPIO) et un message '
        'dans la fenêtre du sysop (groupe « Message au sysop »). Chaque commande va dans le journal de sécurité.',
        'Přijímají se jen: výstupy GPIO uvolněné pro MQTT u pinu (Nastavení > GPIO) a zpráva do okna sysopa '
        '(skupina „Zpráva sysopovi“). Každý příkaz jde do bezpečnostního logu.',
        'Przyjmowane są tylko: wyjścia GPIO zwolnione dla MQTT na pinie (Ustawienia > GPIO) i wiadomość w oknie '
        'sysopa (grupa „Wiadomość do sysopa”). Każde polecenie trafia do dziennika bezpieczeństwa.',
        'Só se aceitam: saídas GPIO libertadas para MQTT por pino (Definições > GPIO) e uma mensagem na janela do '
        'sysop (grupo “Mensagem ao sysop”). Cada comando vai para o registo de segurança.',
        'Si accettano solo: uscite GPIO abilitate per MQTT su ogni pin (Impostazioni > GPIO) e un messaggio nella '
        'finestra del sysop (gruppo «Messaggio al sysop»). Ogni comando va nel log di sicurezza.',
        'Принимаются только: выходы GPIO, разрешённые для MQTT на пине (Настройки > GPIO), и сообщение в окно '
        'сисопа (группа «Сообщение сисопу»). Каждая команда попадает в журнал безопасности.',
        'Приймаються лише: виходи GPIO, дозволені для MQTT на піні (Налаштування > GPIO), і повідомлення у вікно '
        'сисопа (група «Повідомлення сисопу»). Кожна команда потрапляє в журнал безпеки.',
        'Solo se aceptan: salidas GPIO liberadas para MQTT en cada pin (Ajustes > GPIO) y un mensaje en la '
        'ventana del sysop (grupo «Mensaje al sysop»). Cada comando va al registro de seguridad.'),
    'mqtt_s_cmd_local': (
        'Einschalten nur am PoPT-Rechner. In der Fern-GUI ist der Haken grau, solange er aus ist.',
        'Switching on only at the PoPT computer. In the remote GUI the tick is grey while it is off.',
        'Inschakelen alleen op de PoPT-computer. In de GUI op afstand is het vinkje grijs zolang het uit staat.',
        'Activation uniquement sur l’ordinateur PoPT. Dans l’interface à distance, la case reste grisée tant '
        'qu’elle est décochée.',
        'Zapnout jen na počítači PoPT. Ve vzdáleném GUI je zaškrtávátko šedé, dokud je vypnuto.',
        'Włączyć tylko na komputerze PoPT. W zdalnym GUI pole jest szare, dopóki jest wyłączone.',
        'Ligar só no computador do PoPT. Na GUI remota a caixa fica cinzenta enquanto estiver desligada.',
        'Attivare solo sul computer di PoPT. Nella GUI remota la casella è grigia finché è spenta.',
        'Включить можно только на компьютере PoPT. В удалённом GUI флажок серый, пока он выключен.',
        'Увімкнути можна лише на комп’ютері PoPT. У віддаленому GUI прапорець сірий, доки його вимкнено.',
        'Activar solo en el ordenador de PoPT. En la GUI remota la casilla está gris mientras esté apagada.'),
    'mqtt_s_cmd_confirm': (
        'Befehle von Home Assistant annehmen? Wer Zugang zum Broker hat, kann dann freigegebene GPIO-Ausgänge '
        'schalten und ins Sysop-Fenster schreiben.',
        'Accept commands from Home Assistant? Whoever has access to the broker can then switch released GPIO '
        'outputs and write into the sysop window.',
        'Opdrachten van Home Assistant aannemen? Wie toegang tot de broker heeft, kan dan vrijgegeven '
        'GPIO-uitgangen schakelen en in het sysopvenster schrijven.',
        'Accepter les commandes de Home Assistant ? Quiconque a accès au broker pourra alors commuter les sorties '
        'GPIO autorisées et écrire dans la fenêtre du sysop.',
        'Přijímat příkazy z Home Assistant? Kdo má přístup k brokeru, pak může spínat uvolněné výstupy GPIO a '
        'psát do okna sysopa.',
        'Przyjmować polecenia z Home Assistant? Kto ma dostęp do brokera, może wtedy przełączać zwolnione wyjścia '
        'GPIO i pisać w oknie sysopa.',
        'Aceitar comandos do Home Assistant? Quem tiver acesso ao broker pode então comutar saídas GPIO '
        'libertadas e escrever na janela do sysop.',
        'Accettare comandi da Home Assistant? Chi ha accesso al broker potrà allora commutare le uscite GPIO '
        'abilitate e scrivere nella finestra del sysop.',
        'Принимать команды от Home Assistant? Кто имеет доступ к брокеру, сможет переключать разрешённые выходы '
        'GPIO и писать в окно сисопа.',
        'Приймати команди від Home Assistant? Хто має доступ до брокера, зможе перемикати дозволені виходи GPIO '
        'і писати у вікно сисопа.',
        '¿Aceptar comandos de Home Assistant? Quien tenga acceso al bróker podrá conmutar salidas GPIO liberadas '
        'y escribir en la ventana del sysop.'),

    # ------------------------------------------------------------------ errors: "<label>: <text>"
    'mqtt_s_err_range': (
        'erlaubt {} bis {}', 'allowed {} to {}', 'toegestaan {} tot {}', 'autorisé de {} à {}',
        'povoleno {} až {}', 'dozwolone od {} do {}', 'permitido de {} a {}', 'consentito da {} a {}',
        'допустимо от {} до {}', 'дозволено від {} до {}', 'permitido de {} a {}'),
    'mqtt_s_err_text': (
        'ungültiges Zeichen oder länger als {} Zeichen', 'invalid character or longer than {} characters',
        'ongeldig teken of langer dan {} tekens', 'caractère non valide ou plus de {} caractères',
        'neplatný znak nebo delší než {} znaků', 'nieprawidłowy znak lub dłuższe niż {} znaków',
        'carácter inválido ou mais de {} caracteres', 'carattere non valido o più lungo di {} caratteri',
        'недопустимый символ или длиннее {} символов', 'недопустимий символ або довше за {} символів',
        'carácter no válido o más de {} caracteres'),
    'mqtt_s_err_prefix': (
        'nur A–Z, a–z, 0–9, _ und -, Ebenen mit /, ohne # und +, höchstens {} Zeichen',
        'only A–Z, a–z, 0–9, _ and -, levels with /, no # or +, at most {} characters',
        'alleen A–Z, a–z, 0–9, _ en -, niveaus met /, zonder # en +, hoogstens {} tekens',
        'seulement A–Z, a–z, 0–9, _ et -, niveaux avec /, sans # ni +, {} caractères au plus',
        'jen A–Z, a–z, 0–9, _ a -, úrovně s /, bez # a +, nejvýše {} znaků',
        'tylko A–Z, a–z, 0–9, _ i -, poziomy z /, bez # i +, najwyżej {} znaków',
        'só A–Z, a–z, 0–9, _ e -, níveis com /, sem # nem +, no máximo {} caracteres',
        'solo A–Z, a–z, 0–9, _ e -, livelli con /, senza # e +, al massimo {} caratteri',
        'только A–Z, a–z, 0–9, _ и -, уровни через /, без # и +, не более {} символов',
        'лише A–Z, a–z, 0–9, _ і -, рівні через /, без # і +, не більше {} символів',
        'solo A–Z, a–z, 0–9, _ y -, niveles con /, sin # ni +, como máximo {} caracteres'),
    'mqtt_s_err_pass': (
        'höchstens {} Zeichen, keine Steuerzeichen', 'at most {} characters, no control characters',
        'hoogstens {} tekens, geen stuurtekens', '{} caractères au plus, sans caractères de contrôle',
        'nejvýše {} znaků, žádné řídicí znaky', 'najwyżej {} znaków, bez znaków sterujących',
        'no máximo {} caracteres, sem caracteres de controlo', 'al massimo {} caratteri, nessun carattere di '
        'controllo', 'не более {} символов, без управляющих символов', 'не більше {} символів, без керівних '
        'символів', 'como máximo {} caracteres, sin caracteres de control'),
    'mqtt_s_err_no_host': (
        'MQTT ist an, aber der Broker fehlt', 'MQTT is on, but the broker is missing',
        'MQTT staat aan, maar de broker ontbreekt', 'MQTT est activé, mais le broker manque',
        'MQTT je zapnuto, ale chybí broker', 'MQTT jest włączone, ale brakuje brokera',
        'O MQTT está ligado, mas falta o broker', 'MQTT è attivo, ma manca il broker',
        'MQTT включён, но брокер не указан', 'MQTT увімкнено, але брокера не вказано',
        'MQTT está activado, pero falta el bróker'),
}
