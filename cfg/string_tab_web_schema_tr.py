""" Web settings built from the schema (cfg/schema/web.py; the settings tab "Web", gui/settings/web_model.py, and the
    System-Web settings form, web/sys_forms.py) in NL, FR, CZ, PL, PT, IT, RU, UA, ESP (R78 gap audit B7,
    KOORDINATION>WEB-46; texts by DEV-Web, AI translated). A text module (string_tab_*: the arch rule of
    tests/test_ui_port_arch_s2 lets the GUI import it; no STR_TABLE here, tools/lang_gen skips it). The schema keeps DE and EN; here the other languages,
    keyed by the English text of the schema (or of web_model), index 0..8 = language index 2..10 of PoPT.

    text(pair, lang) -> the text of (DE, EN) in language lang: DE 0, EN 1, the others from TR, else EN.
    A schema text without an entry here falls back to EN (a test keeps the table complete). Placeholders '{}' and
    names (TLS, 127.0.0.1, WEBCODE, data/...) stay as they are. Standard library only (Python >= 3.8). """

LANGS = 9           # NL, FR, CZ, PL, PT, IT, RU, UA, ESP

TR = {
    # ------------------------------------------------------------------ TLS and plain text first (SOLL of B7)
    'Allow without TLS': (
        'Toestaan zonder TLS', 'Autoriser sans TLS', 'Povolit bez TLS', 'Zezwól bez TLS', 'Permitir sem TLS',
        'Consenti senza TLS', 'Разрешить без TLS', 'Дозволити без TLS', 'Permitir sin TLS'),
    'Allows running outside 127.0.0.1 without TLS. Login and content then cross the network unencrypted. Can only '
    'be set locally.': (
        'Staat werking buiten 127.0.0.1 zonder TLS toe. Aanmelding en inhoud gaan dan onversleuteld over het '
        'netwerk. Alleen lokaal in te stellen.',
        'Autorise le fonctionnement hors de 127.0.0.1 sans TLS. La connexion et le contenu traversent alors le '
        'réseau sans chiffrement. Réglable seulement en local.',
        'Povolí provoz mimo 127.0.0.1 bez TLS. Přihlášení a obsah pak jdou sítí nešifrovaně. Lze nastavit jen '
        'místně.',
        'Pozwala działać poza 127.0.0.1 bez TLS. Logowanie i treść idą wtedy przez sieć bez szyfrowania. Można '
        'ustawić tylko lokalnie.',
        'Permite funcionar fora de 127.0.0.1 sem TLS. O login e o conteúdo passam então pela rede sem cifra. Só '
        'se pode definir localmente.',
        'Consente di funzionare fuori da 127.0.0.1 senza TLS. Login e contenuti passano allora in rete in chiaro. '
        'Impostabile solo in locale.',
        'Разрешает работу вне 127.0.0.1 без TLS. Вход и содержимое тогда идут по сети без шифрования. '
        'Задаётся только локально.',
        'Дозволяє роботу поза 127.0.0.1 без TLS. Вхід і вміст тоді йдуть мережею без шифрування. Задається лише '
        'локально.',
        'Permite funcionar fuera de 127.0.0.1 sin TLS. El inicio de sesión y el contenido cruzan entonces la red '
        'sin cifrar. Solo se puede ajustar localmente.'),
    'WARNING: Allows the system web outside 127.0.0.1 without TLS. The sysop password then crosses the network in '
    'clear text. Can only be set locally.': (
        'WAARSCHUWING: Staat het systeem-web buiten 127.0.0.1 zonder TLS toe. Het sysop-wachtwoord gaat dan als '
        'leesbare tekst over het netwerk. Alleen lokaal in te stellen.',
        'ATTENTION : autorise le web système hors de 127.0.0.1 sans TLS. Le mot de passe du sysop traverse alors '
        'le réseau en clair. Réglable seulement en local.',
        'VAROVÁNÍ: Povolí systémový web mimo 127.0.0.1 bez TLS. Heslo sysopa pak jde sítí jako čitelný text. Lze '
        'nastavit jen místně.',
        'OSTRZEŻENIE: Pozwala na web systemowy poza 127.0.0.1 bez TLS. Hasło sysopa idzie wtedy przez sieć jawnym '
        'tekstem. Można ustawić tylko lokalnie.',
        'AVISO: Permite a web do sistema fora de 127.0.0.1 sem TLS. A palavra-passe do sysop passa então pela '
        'rede em texto claro. Só se pode definir localmente.',
        'ATTENZIONE: consente il web di sistema fuori da 127.0.0.1 senza TLS. La password del sysop passa allora '
        'in rete in chiaro. Impostabile solo in locale.',
        'ВНИМАНИЕ: разрешает системный веб вне 127.0.0.1 без TLS. Пароль сисопа тогда идёт по сети открытым '
        'текстом. Задаётся только локально.',
        'УВАГА: дозволяє системний веб поза 127.0.0.1 без TLS. Пароль сисопа тоді йде мережею відкритим текстом. '
        'Задається лише локально.',
        'AVISO: permite la web del sistema fuera de 127.0.0.1 sin TLS. La contraseña del sysop cruza entonces la '
        'red en texto claro. Solo se puede ajustar localmente.'),
    'TLS certificate': (
        'TLS-certificaat', 'Certificat TLS', 'Certifikát TLS', 'Certyfikat TLS', 'Certificado TLS',
        'Certificato TLS', 'Сертификат TLS', 'Сертифікат TLS', 'Certificado TLS'),
    'PEM file of the certificate. Set together with the key = TLS.': (
        'PEM-bestand van het certificaat. Samen met de sleutel ingesteld = TLS.',
        'Fichier PEM du certificat. Défini avec la clé = TLS.',
        'Soubor PEM certifikátu. Nastaven spolu s klíčem = TLS.',
        'Plik PEM certyfikatu. Ustawiony razem z kluczem = TLS.',
        'Ficheiro PEM do certificado. Definido junto com a chave = TLS.',
        'File PEM del certificato. Impostato insieme alla chiave = TLS.',
        'PEM-файл сертификата. Задан вместе с ключом = TLS.',
        'PEM-файл сертифіката. Заданий разом із ключем = TLS.',
        'Archivo PEM del certificado. Junto con la clave = TLS.'),
    'TLS key file': (
        'TLS-sleutelbestand', 'Fichier de clé TLS', 'Soubor klíče TLS', 'Plik klucza TLS', 'Ficheiro da chave TLS',
        'File della chiave TLS', 'Файл ключа TLS', 'Файл ключа TLS', 'Archivo de clave TLS'),
    'PEM file of the private key.': (
        'PEM-bestand van de privésleutel.', 'Fichier PEM de la clé privée.', 'Soubor PEM soukromého klíče.',
        'Plik PEM klucza prywatnego.', 'Ficheiro PEM da chave privada.', 'File PEM della chiave privata.',
        'PEM-файл закрытого ключа.', 'PEM-файл закритого ключа.', 'Archivo PEM de la clave privada.'),
    'Address the listener binds to. 127.0.0.1 = this computer only. Anything else needs TLS.': (
        'Adres waarop de listener luistert. 127.0.0.1 = alleen deze computer. Al het andere heeft TLS nodig.',
        "Adresse d'écoute du listener. 127.0.0.1 = cet ordinateur seulement. Tout le reste exige TLS.",
        'Adresa, na které listener naslouchá. 127.0.0.1 = jen tento počítač. Cokoli jiného vyžaduje TLS.',
        'Adres, na którym nasłuchuje listener. 127.0.0.1 = tylko ten komputer. Wszystko inne wymaga TLS.',
        'Endereço em que o listener escuta. 127.0.0.1 = só este computador. Qualquer outro precisa de TLS.',
        'Indirizzo su cui ascolta il listener. 127.0.0.1 = solo questo computer. Tutto il resto richiede TLS.',
        'Адрес, на котором слушает listener. 127.0.0.1 = только этот компьютер. Всё остальное требует TLS.',
        'Адреса, на якій слухає listener. 127.0.0.1 = лише цей комп\'ютер. Усе інше потребує TLS.',
        'Dirección en la que escucha el listener. 127.0.0.1 = solo este ordenador. Cualquier otra necesita TLS.'),
    'Behind reverse proxy': (
        'Achter reverse proxy', 'Derrière un reverse proxy', 'Za reverzní proxy', 'Za reverse proxy',
        'Atrás de reverse proxy', 'Dietro reverse proxy', 'За обратным прокси', 'За зворотним проксі',
        'Detrás de proxy inverso'),
    'Requests come through a reverse proxy. Its address must be listed in the security configuration '
    '(trusted_proxies).': (
        'Verzoeken komen via een reverse proxy. Het adres daarvan moet in de beveiligingsconfiguratie staan '
        '(trusted_proxies).',
        'Les requêtes passent par un reverse proxy. Son adresse doit figurer dans la configuration de sécurité '
        '(trusted_proxies).',
        'Požadavky přicházejí přes reverzní proxy. Její adresa musí být v konfiguraci zabezpečení '
        '(trusted_proxies).',
        'Żądania przychodzą przez reverse proxy. Jego adres musi być w konfiguracji bezpieczeństwa '
        '(trusted_proxies).',
        'Os pedidos vêm através de um reverse proxy. O seu endereço tem de estar na configuração de segurança '
        '(trusted_proxies).',
        'Le richieste arrivano tramite un reverse proxy. Il suo indirizzo deve essere nella configurazione di '
        'sicurezza (trusted_proxies).',
        'Запросы приходят через обратный прокси. Его адрес должен быть в настройках безопасности '
        '(trusted_proxies).',
        'Запити приходять через зворотний проксі. Його адреса має бути в налаштуваннях безпеки '
        '(trusted_proxies).',
        'Las peticiones llegan a través de un proxy inverso. Su dirección debe figurar en la configuración de '
        'seguridad (trusted_proxies).'),
    'Allow actions': (
        'Acties toestaan', 'Autoriser les actions', 'Povolit akce', 'Zezwól na akcje', 'Permitir ações',
        'Consenti azioni', 'Разрешить действия', 'Дозволити дії', 'Permitir acciones'),
    'System web stage B: the sysop may act over the page (e.g. lift a ban, unlock a login, limit an account, switch '
    'an own rule off, release a BBS mail), not only read. Every action with role, rate limit, checks and audit. From '
    'this computer only. Can only be set locally: an import or remote access never switches this on.': (
        'Systeem-web fase B: de sysop kan via de pagina handelen (bijv. een ban opheffen, een login ontgrendelen, '
        'een account beperken, een eigen regel uitschakelen, een BBS-mail vrijgeven), niet alleen lezen. Elke actie '
        'met rol, snelheidslimiet, controles en audit. Alleen vanaf deze computer. Alleen lokaal in te stellen: '
        'een import of toegang op afstand zet dit nooit aan.',
        "Web système niveau B : le sysop peut agir depuis la page (p. ex. lever un bannissement, débloquer une "
        "connexion, limiter un compte, désactiver une règle propre, libérer un mail BBS), pas seulement lire. "
        "Chaque action avec rôle, limite de débit, contrôles et audit. Depuis cet ordinateur seulement. Réglable "
        "seulement en local : un import ou un accès distant ne l'active jamais.",
        'Systémový web stupeň B: sysop může přes stránku jednat (např. zrušit ban, odemknout přihlášení, omezit '
        'účet, vypnout vlastní pravidlo, uvolnit poštu BBS), ne jen číst. Každá akce s rolí, limitem, kontrolami a '
        'auditem. Jen z tohoto počítače. Lze nastavit jen místně: import ani vzdálený přístup to nikdy nezapne.',
        'Web systemowy etap B: sysop może działać przez stronę (np. zdjąć bana, odblokować logowanie, ograniczyć '
        'konto, wyłączyć własną regułę, zwolnić pocztę BBS), nie tylko czytać. Każda akcja z rolą, limitem, '
        'kontrolami i audytem. Tylko z tego komputera. Można ustawić tylko lokalnie: import ani dostęp zdalny '
        'nigdy tego nie włączy.',
        'Web do sistema fase B: o sysop pode agir pela página (p. ex. levantar um ban, desbloquear um login, '
        'limitar uma conta, desligar uma regra própria, libertar um mail BBS), não só ler. Cada ação com papel, '
        'limite de ritmo, verificações e auditoria. Só a partir deste computador. Só se pode definir localmente: '
        'uma importação ou acesso remoto nunca liga isto.',
        'Web di sistema livello B: il sysop può agire dalla pagina (p. es. togliere un ban, sbloccare un login, '
        'limitare un account, spegnere una propria regola, rilasciare una mail BBS), non solo leggere. Ogni azione '
        'con ruolo, limite di frequenza, controlli e audit. Solo da questo computer. Impostabile solo in locale: '
        'un import o un accesso remoto non lo accende mai.',
        'Системный веб, ступень B: сисоп может действовать через страницу (например, снять бан, разблокировать '
        'вход, ограничить учётную запись, выключить своё правило, выпустить почту BBS), а не только читать. Каждое '
        'действие с ролью, ограничением частоты, проверками и аудитом. Только с этого компьютера. Задаётся только '
        'локально: импорт или удалённый доступ никогда это не включают.',
        'Системний веб, ступінь B: сисоп може діяти через сторінку (наприклад, зняти бан, розблокувати вхід, '
        'обмежити обліковий запис, вимкнути власне правило, випустити пошту BBS), а не лише читати. Кожна дія з '
        'роллю, обмеженням частоти, перевірками та аудитом. Лише з цього комп\'ютера. Задається лише локально: '
        'імпорт або віддалений доступ ніколи цього не вмикають.',
        'Web del sistema fase B: el sysop puede actuar desde la página (p. ej. levantar un baneo, desbloquear un '
        'inicio de sesión, limitar una cuenta, apagar una regla propia, liberar un correo BBS), no solo leer. Cada '
        'acción con rol, límite de ritmo, comprobaciones y auditoría. Solo desde este ordenador. Solo se puede '
        'ajustar localmente: una importación o el acceso remoto nunca lo activan.'),
    # ------------------------------------------------------------------ groups
    'Web interface': (
        'Webinterface', 'Interface web', 'Webové rozhraní', 'Interfejs WWW', 'Interface web', 'Interfaccia web',
        'Веб-интерфейс', 'Веб-інтерфейс', 'Interfaz web'),
    'BBS web': ('BBS-web', 'Web BBS', 'Web BBS', 'Web BBS', 'Web da BBS', 'Web BBS', 'Веб BBS', 'Веб BBS',
                'Web BBS'),
    'System web': ('Systeem-web', 'Web système', 'Systémový web', 'Web systemowy', 'Web do sistema',
                   'Web di sistema', 'Системный веб', 'Системний веб', 'Web del sistema'),
    # ------------------------------------------------------------------ connection
    'Enabled': ('Ingeschakeld', 'Activé', 'Zapnuto', 'Włączony', 'Ligado', 'Attivo', 'Включён', 'Увімкнено',
                'Activado'),
    'Starts the listener of this area.': (
        'Start de listener van dit gedeelte.', 'Démarre le listener de cette partie.',
        'Spustí listener této části.', 'Uruchamia listener tej części.', 'Inicia o listener desta parte.',
        'Avvia il listener di questa parte.', 'Запускает listener этой части.', 'Запускає listener цієї частини.',
        'Inicia el listener de esta parte.'),
    'Address': ('Adres', 'Adresse', 'Adresa', 'Adres', 'Endereço', 'Indirizzo', 'Адрес', 'Адреса', 'Dirección'),
    'Port': ('Poort', 'Port', 'Port', 'Port', 'Porta', 'Porta', 'Порт', 'Порт', 'Puerto'),
    'TCP port of the listener. The server does not start on ports browsers block.': (
        'TCP-poort van de listener. Op poorten die browsers blokkeren start de server niet.',
        'Port TCP du listener. Le serveur ne démarre pas sur les ports que les navigateurs bloquent.',
        'Port TCP listeneru. Na portech, které prohlížeče blokují, server nespustí.',
        'Port TCP listenera. Serwer nie startuje na portach blokowanych przez przeglądarki.',
        'Porta TCP do listener. O servidor não arranca em portas que os navegadores bloqueiam.',
        'Porta TCP del listener. Il server non parte su porte bloccate dai browser.',
        'TCP-порт listener. На портах, которые блокируют браузеры, сервер не запускается.',
        'TCP-порт listener. На портах, які блокують браузери, сервер не запускається.',
        'Puerto TCP del listener. El servidor no arranca en puertos que los navegadores bloquean.'),
    'Allowed host names': (
        'Toegestane hostnamen', "Noms d'hôte autorisés", 'Povolené názvy hostitelů', 'Dozwolone nazwy hostów',
        'Nomes de host permitidos', 'Nomi host consentiti', 'Разрешённые имена хостов', 'Дозволені імена хостів',
        'Nombres de host permitidos'),
    'Host headers accepted in addition to the address, as name or name:port.': (
        'Host-headers die naast het adres worden geaccepteerd, als naam of naam:poort.',
        "En-têtes Host acceptés en plus de l'adresse, comme nom ou nom:port.",
        'Hlavičky Host přijímané navíc k adrese, jako název nebo název:port.',
        'Nagłówki Host akceptowane oprócz adresu, jako nazwa lub nazwa:port.',
        'Cabeçalhos Host aceites além do endereço, como nome ou nome:porta.',
        "Intestazioni Host accettate oltre all'indirizzo, come nome o nome:porta.",
        'Заголовки Host, принимаемые помимо адреса, как имя или имя:порт.',
        'Заголовки Host, що приймаються окрім адреси, як ім\'я або ім\'я:порт.',
        'Cabeceras Host aceptadas además de la dirección, como nombre o nombre:puerto.'),
    # ------------------------------------------------------------------ limits
    'Max. connections': (
        'Max. verbindingen', 'Connexions max.', 'Max. spojení', 'Maks. połączeń', 'Máx. ligações',
        'Max. connessioni', 'Макс. соединений', 'Макс. з\'єднань', 'Máx. conexiones'),
    'Simultaneous connections of the listener.': (
        'Gelijktijdige verbindingen van de listener.', 'Connexions simultanées du listener.',
        'Současná spojení listeneru.', 'Jednoczesne połączenia listenera.', 'Ligações simultâneas do listener.',
        'Connessioni simultanee del listener.', 'Одновременные соединения listener.',
        'Одночасні з\'єднання listener.', 'Conexiones simultáneas del listener.'),
    'Max. connections per IP': (
        'Max. verbindingen per IP', 'Connexions max. par IP', 'Max. spojení na IP', 'Maks. połączeń na IP',
        'Máx. ligações por IP', 'Max. connessioni per IP', 'Макс. соединений на IP', 'Макс. з\'єднань на IP',
        'Máx. conexiones por IP'),
    'Simultaneous connections of one IP; behind a proxy, requests of one client.': (
        'Gelijktijdige verbindingen van één IP; achter een proxy, verzoeken van één client.',
        "Connexions simultanées d'une IP ; derrière un proxy, requêtes d'un client.",
        'Současná spojení jedné IP; za proxy požadavky jednoho klienta.',
        'Jednoczesne połączenia jednego IP; za proxy żądania jednego klienta.',
        'Ligações simultâneas de um IP; atrás de um proxy, pedidos de um cliente.',
        'Connessioni simultanee di un IP; dietro un proxy, richieste di un client.',
        'Одновременные соединения одного IP; за прокси — запросы одного клиента.',
        'Одночасні з\'єднання одного IP; за проксі — запити одного клієнта.',
        'Conexiones simultáneas de una IP; detrás de un proxy, peticiones de un cliente.'),
    'Header timeout': (
        'Header-timeout', "Délai d'en-tête", 'Časový limit hlavičky', 'Limit czasu nagłówka',
        'Tempo limite do cabeçalho', 'Timeout intestazione', 'Тайм-аут заголовка', 'Тайм-аут заголовка',
        'Tiempo límite de cabecera'),
    'Time from the first byte to the end of the request head.': (
        'Tijd van de eerste byte tot het einde van de verzoekkop.',
        "Temps du premier octet à la fin de l'en-tête de la requête.",
        'Čas od prvního bajtu do konce hlavičky požadavku.',
        'Czas od pierwszego bajtu do końca nagłówka żądania.',
        'Tempo do primeiro byte até ao fim do cabeçalho do pedido.',
        "Tempo dal primo byte alla fine dell'intestazione della richiesta.",
        'Время от первого байта до конца заголовка запроса.',
        'Час від першого байта до кінця заголовка запиту.',
        'Tiempo desde el primer byte hasta el final de la cabecera de la petición.'),
    'Body timeout': (
        'Body-timeout', 'Délai du corps', 'Časový limit těla', 'Limit czasu treści', 'Tempo limite do corpo',
        'Timeout corpo', 'Тайм-аут тела', 'Тайм-аут тіла', 'Tiempo límite del cuerpo'),
    'Time for the body of a request.': (
        'Tijd voor de body van een verzoek.', "Temps pour le corps d'une requête.", 'Čas pro tělo požadavku.',
        'Czas na treść żądania.', 'Tempo para o corpo de um pedido.', 'Tempo per il corpo di una richiesta.',
        'Время на тело запроса.', 'Час на тіло запиту.', 'Tiempo para el cuerpo de una petición.'),
    'Keep-alive': ('Keep-alive', 'Keep-alive', 'Keep-alive', 'Keep-alive', 'Keep-alive', 'Keep-alive',
                   'Keep-alive', 'Keep-alive', 'Keep-alive'),
    'Idle time between two requests of a connection.': (
        'Wachttijd tussen twee verzoeken van een verbinding.', "Temps d'inactivité entre deux requêtes d'une "
        "connexion.", 'Doba nečinnosti mezi dvěma požadavky jednoho spojení.',
        'Czas bezczynności między dwoma żądaniami połączenia.', 'Tempo inativo entre dois pedidos de uma ligação.',
        'Tempo di inattività tra due richieste di una connessione.',
        'Время простоя между двумя запросами соединения.', 'Час простою між двома запитами з\'єднання.',
        'Tiempo inactivo entre dos peticiones de una conexión.'),
    'Max. head size': (
        'Max. grootte kop', "Taille max. d'en-tête", 'Max. velikost hlavičky', 'Maks. rozmiar nagłówka',
        'Tamanho máx. do cabeçalho', 'Dimensione max. intestazione', 'Макс. размер заголовка',
        'Макс. розмір заголовка', 'Tamaño máx. de cabecera'),
    'Size of the request head.': (
        'Grootte van de verzoekkop.', "Taille de l'en-tête de la requête.", 'Velikost hlavičky požadavku.',
        'Rozmiar nagłówka żądania.', 'Tamanho do cabeçalho do pedido.',
        "Dimensione dell'intestazione della richiesta.", 'Размер заголовка запроса.', 'Розмір заголовка запиту.',
        'Tamaño de la cabecera de la petición.'),
    'Max. body size': (
        'Max. grootte body', 'Taille max. du corps', 'Max. velikost těla', 'Maks. rozmiar treści',
        'Tamanho máx. do corpo', 'Dimensione max. corpo', 'Макс. размер тела', 'Макс. розмір тіла',
        'Tamaño máx. del cuerpo'),
    'Size of a request body.': (
        'Grootte van een verzoekbody.', "Taille du corps d'une requête.", 'Velikost těla požadavku.',
        'Rozmiar treści żądania.', 'Tamanho do corpo de um pedido.', 'Dimensione del corpo di una richiesta.',
        'Размер тела запроса.', 'Розмір тіла запиту.', 'Tamaño del cuerpo de una petición.'),
    'Session: idle': (
        'Sessie: inactief', 'Session : inactivité', 'Relace: nečinnost', 'Sesja: bezczynność', 'Sessão: inativa',
        'Sessione: inattività', 'Сеанс: простой', 'Сеанс: простій', 'Sesión: inactividad'),
    'Logout after this many minutes without activity.': (
        'Afmelden na zoveel minuten zonder activiteit.', 'Déconnexion après autant de minutes sans activité.',
        'Odhlášení po tolika minutách bez činnosti.', 'Wylogowanie po tylu minutach bez aktywności.',
        'Logout após estes minutos sem atividade.', 'Logout dopo tanti minuti senza attività.',
        'Выход после стольких минут без активности.', 'Вихід після стількох хвилин без активності.',
        'Cierre de sesión tras estos minutos sin actividad.'),
    'Session: maximum': (
        'Sessie: maximum', 'Session : maximum', 'Relace: maximum', 'Sesja: maksimum', 'Sessão: máximo',
        'Sessione: massimo', 'Сеанс: максимум', 'Сеанс: максимум', 'Sesión: máximo'),
    'Logout after this many hours at the latest.': (
        'Uiterlijk na zoveel uren afmelden.', 'Déconnexion au plus tard après autant d\'heures.',
        'Odhlášení nejpozději po tolika hodinách.', 'Wylogowanie najpóźniej po tylu godzinach.',
        'Logout no máximo após estas horas.', 'Logout al più tardi dopo tante ore.',
        'Выход не позднее чем через столько часов.', 'Вихід не пізніше ніж через стільки годин.',
        'Cierre de sesión como mucho tras estas horas.'),
    # ------------------------------------------------------------------ BBS web functions
    'Registration by radio': (
        'Registratie via radio', 'Inscription par radio', 'Registrace rádiem', 'Rejestracja przez radio',
        'Registo por rádio', 'Registrazione via radio', 'Регистрация по радио', 'Реєстрація по радіо',
        'Registro por radio'),
    'Accounts by radio confirmation (WEBCODE in the BOX). Off: only the sysop sets up accounts.': (
        'Accounts via bevestiging per radio (WEBCODE in de BOX). Uit: alleen de sysop maakt accounts aan.',
        'Comptes par confirmation radio (WEBCODE dans la BOX). Désactivé : seul le sysop crée les comptes.',
        'Účty potvrzením rádiem (WEBCODE v BOX). Vypnuto: účty zakládá jen sysop.',
        'Konta przez potwierdzenie radiowe (WEBCODE w BOX). Wyłączone: konta zakłada tylko sysop.',
        'Contas por confirmação via rádio (WEBCODE na BOX). Desligado: só o sysop cria contas.',
        'Account con conferma via radio (WEBCODE nella BOX). Spento: solo il sysop crea gli account.',
        'Учётные записи через подтверждение по радио (WEBCODE в BOX). Выкл.: учётные записи создаёт только сисоп.',
        'Облікові записи через підтвердження по радіо (WEBCODE у BOX). Вимк.: облікові записи створює лише сисоп.',
        'Cuentas por confirmación por radio (WEBCODE en la BOX). Apagado: solo el sysop crea cuentas.'),
    'Approval by the sysop': (
        'Goedkeuring door de sysop', 'Validation par le sysop', 'Schválení sysopem', 'Zatwierdzenie przez sysopa',
        'Aprovação pelo sysop', 'Approvazione del sysop', 'Одобрение сисопом', 'Схвалення сисопом',
        'Aprobación del sysop'),
    'New accounts may only read until the sysop approves them.': (
        'Nieuwe accounts mogen alleen lezen tot de sysop ze goedkeurt.',
        'Les nouveaux comptes peuvent seulement lire tant que le sysop ne les a pas validés.',
        'Nové účty smějí jen číst, dokud je sysop neschválí.',
        'Nowe konta mogą tylko czytać, dopóki sysop ich nie zatwierdzi.',
        'Contas novas só podem ler até o sysop as aprovar.',
        'I nuovi account possono solo leggere finché il sysop non li approva.',
        'Новые учётные записи могут только читать, пока сисоп их не одобрит.',
        'Нові облікові записи можуть лише читати, доки сисоп їх не схвалить.',
        'Las cuentas nuevas solo pueden leer hasta que el sysop las apruebe.'),
    'APRS map on the web page': (
        'APRS-kaart op de webpagina', 'Carte APRS sur la page web', 'Mapa APRS na webové stránce',
        'Mapa APRS na stronie WWW', 'Mapa APRS na página web', 'Mappa APRS sulla pagina web',
        'Карта APRS на веб-странице', 'Мапа APRS на веб-сторінці', 'Mapa APRS en la página web'),
    'Logged-in web users see the APRS stations, weather stations and objects this station heard in the tab "Map". '
    'Without map tiles: the browser asks no other server.': (
        'Aangemelde webgebruikers zien in het tabblad "Kaart" de APRS-stations, weerstations en objecten die dit '
        'station hoorde. Zonder kaarttegels: de browser vraagt geen andere server.',
        'Les utilisateurs web connectés voient dans l\'onglet "Carte" les stations APRS, stations météo et objets '
        'entendus par cette station. Sans tuiles de carte : le navigateur ne contacte aucun autre serveur.',
        'Přihlášení weboví uživatelé vidí na kartě "Mapa" stanice APRS, meteostanice a objekty, které tato stanice '
        'slyšela. Bez dlaždic mapy: prohlížeč se neptá jiného serveru.',
        'Zalogowani użytkownicy WWW widzą w zakładce "Mapa" stacje APRS, stacje pogodowe i obiekty słyszane przez '
        'tę stację. Bez kafelków mapy: przeglądarka nie pyta innego serwera.',
        'Os utilizadores web com sessão veem no separador "Mapa" as estações APRS, estações meteorológicas e '
        'objetos que esta estação ouviu. Sem mosaicos de mapa: o navegador não contacta outro servidor.',
        'Gli utenti web connessi vedono nella scheda "Mappa" le stazioni APRS, le stazioni meteo e gli oggetti '
        'ascoltati da questa stazione. Senza tessere di mappa: il browser non interroga altri server.',
        'Вошедшие веб-пользователи видят на вкладке "Карта" станции APRS, метеостанции и объекты, которые слышала '
        'эта станция. Без тайлов карты: браузер не обращается к другим серверам.',
        'Веб-користувачі, що увійшли, бачать на вкладці "Мапа" станції APRS, метеостанції та об\'єкти, які чула ця '
        'станція. Без тайлів мапи: браузер не звертається до інших серверів.',
        'Los usuarios web con sesión ven en la pestaña "Mapa" las estaciones APRS, estaciones meteorológicas y '
        'objetos que oyó esta estación. Sin teselas de mapa: el navegador no consulta otro servidor.'),
    'Converse over the web page': (
        'Converse via de webpagina', 'Converse par la page web', 'Converse přes webovou stránku',
        'Converse przez stronę WWW', 'Converse pela página web', 'Converse dalla pagina web',
        'Converse через веб-страницу', 'Converse через веб-сторінку', 'Converse desde la página web'),
    'Approved web users can join the converse (tab "Converse"). Whether their texts go over host links is set in '
    'the converse tab (local only by default).': (
        'Goedgekeurde webgebruikers kunnen meedoen aan de converse (tabblad "Converse"). Of hun teksten over '
        'host-links gaan, staat in het converse-tabblad (standaard alleen lokaal).',
        'Les utilisateurs web validés peuvent rejoindre le converse (onglet "Converse"). Si leurs textes passent '
        'par les liens d\'hôtes se règle dans l\'onglet converse (local seulement par défaut).',
        'Schválení weboví uživatelé se mohou připojit ke converse (karta "Converse"). Zda jejich texty jdou přes '
        'spojení hostitelů, se nastavuje na kartě converse (výchozí jen místně).',
        'Zatwierdzeni użytkownicy WWW mogą dołączyć do converse (zakładka "Converse"). Czy ich teksty idą przez '
        'łącza hostów, ustawia się w zakładce converse (domyślnie tylko lokalnie).',
        'Utilizadores web aprovados podem entrar no converse (separador "Converse"). Se os textos passam pelas '
        'ligações de host define-se no separador converse (por omissão só local).',
        'Gli utenti web approvati possono partecipare al converse (scheda "Converse"). Se i loro testi passano sui '
        'collegamenti host si imposta nella scheda converse (di default solo locale).',
        'Одобренные веб-пользователи могут участвовать в converse (вкладка "Converse"). Идут ли их тексты по '
        'связям хостов, задаётся на вкладке converse (по умолчанию только локально).',
        'Схвалені веб-користувачі можуть долучитися до converse (вкладка "Converse"). Чи йдуть їхні тексти '
        'зв\'язками хостів, задається на вкладці converse (типово лише локально).',
        'Los usuarios web aprobados pueden unirse al converse (pestaña "Converse"). Si sus textos van por los '
        'enlaces de host se ajusta en la pestaña converse (por defecto solo local).'),
    'Write mails over the web page': (
        'Mails schrijven via de webpagina', 'Écrire des mails par la page web', 'Psát poštu přes webovou stránku',
        'Pisanie poczty przez stronę WWW', 'Escrever mails pela página web', 'Scrivere mail dalla pagina web',
        'Писать письма через веб-страницу', 'Писати листи через веб-сторінку',
        'Escribir correos desde la página web'),
    'Approved web users write and answer personal messages (PN). The sender is always the logged-in call; checks and '
    'forward as at the prompt. Limits: 5 in 10 minutes, 30 a day. An import or remote access never switches this '
    'on.': (
        'Goedgekeurde webgebruikers schrijven en beantwoorden persoonlijke berichten (PN). Afzender is altijd de '
        'aangemelde roepnaam; controles en forward als bij de prompt. Grenzen: 5 in 10 minuten, 30 per dag. Een '
        'import of toegang op afstand zet dit nooit aan.',
        'Les utilisateurs web validés écrivent et répondent à des messages personnels (PN). L\'expéditeur est '
        'toujours l\'indicatif connecté ; contrôles et forward comme à l\'invite. Limites : 5 en 10 minutes, 30 '
        'par jour. Un import ou un accès distant ne l\'active jamais.',
        'Schválení weboví uživatelé píší a odpovídají na osobní zprávy (PN). Odesílatel je vždy přihlášená '
        'značka; kontroly a forward jako na výzvě. Limity: 5 za 10 minut, 30 za den. Import ani vzdálený přístup '
        'to nikdy nezapne.',
        'Zatwierdzeni użytkownicy WWW piszą i odpowiadają na wiadomości osobiste (PN). Nadawcą jest zawsze '
        'zalogowany znak; kontrole i forward jak przy prompcie. Limity: 5 w 10 minut, 30 dziennie. Import ani '
        'dostęp zdalny nigdy tego nie włączy.',
        'Utilizadores web aprovados escrevem e respondem a mensagens pessoais (PN). O remetente é sempre o '
        'indicativo com sessão; verificações e forward como no prompt. Limites: 5 em 10 minutos, 30 por dia. Uma '
        'importação ou acesso remoto nunca liga isto.',
        'Gli utenti web approvati scrivono e rispondono a messaggi personali (PN). Il mittente è sempre il '
        'nominativo connesso; controlli e forward come al prompt. Limiti: 5 in 10 minuti, 30 al giorno. Un import '
        'o un accesso remoto non lo accende mai.',
        'Одобренные веб-пользователи пишут личные сообщения (PN) и отвечают на них. Отправитель всегда вошедший '
        'позывной; проверки и forward как в приглашении. Пределы: 5 за 10 минут, 30 в день. Импорт или удалённый '
        'доступ никогда это не включают.',
        'Схвалені веб-користувачі пишуть особисті повідомлення (PN) і відповідають на них. Відправник завжди '
        'позивний, що увійшов; перевірки та forward як у запрошенні. Межі: 5 за 10 хвилин, 30 на день. Імпорт або '
        'віддалений доступ ніколи цього не вмикають.',
        'Los usuarios web aprobados escriben y responden mensajes personales (PN). El remitente es siempre el '
        'indicativo con sesión; comprobaciones y forward como en el prompt. Límites: 5 en 10 minutos, 30 al día. '
        'Una importación o el acceso remoto nunca lo activan.'),
    'Write bulletins over the web page': (
        'Bulletins schrijven via de webpagina', 'Écrire des bulletins par la page web',
        'Psát bulletiny přes webovou stránku', 'Pisanie biuletynów przez stronę WWW',
        'Escrever boletins pela página web', 'Scrivere bollettini dalla pagina web',
        'Писать бюллетени через веб-страницу', 'Писати бюлетені через веб-сторінку',
        'Escribir boletines desde la página web'),
    'Bulletins too, only into the distributors of the BBS list "web bulletins: distributors" (empty = none). At most '
    '3 a day per account.': (
        'Ook bulletins, alleen naar de verdelers van de BBS-lijst "web bulletins: distributors" (leeg = geen). '
        'Hoogstens 3 per dag per account.',
        'Aussi des bulletins, seulement vers les distributeurs de la liste BBS "web bulletins: distributors" '
        '(vide = aucun). Au plus 3 par jour et par compte.',
        'Také bulletiny, jen do distributorů seznamu BBS "web bulletins: distributors" (prázdný = žádný). Nejvýše 3 '
        'denně na účet.',
        'Także biuletyny, tylko do dystrybutorów z listy BBS "web bulletins: distributors" (pusta = żaden). '
        'Najwyżej 3 dziennie na konto.',
        'Também boletins, só para os distribuidores da lista BBS "web bulletins: distributors" (vazia = nenhum). '
        'No máximo 3 por dia por conta.',
        'Anche bollettini, solo nei distributori della lista BBS "web bulletins: distributors" (vuota = nessuno). '
        'Al massimo 3 al giorno per account.',
        'Также бюллетени, только в дистрибьюторы списка BBS "web bulletins: distributors" (пусто = никуда). Не '
        'более 3 в день на учётную запись.',
        'Також бюлетені, лише в дистриб\'ютори списку BBS "web bulletins: distributors" (порожньо = нікуди). Не '
        'більше 3 на день на обліковий запис.',
        'También boletines, solo a los distribuidores de la lista BBS "web bulletins: distributors" (vacía = '
        'ninguno). Como mucho 3 al día por cuenta.'),
    # ------------------------------------------------------------------ map
    'Map: time window': (
        'Kaart: tijdvenster', 'Carte : fenêtre de temps', 'Mapa: časové okno', 'Mapa: okno czasowe',
        'Mapa: janela de tempo', 'Mappa: finestra temporale', 'Карта: окно времени', 'Мапа: вікно часу',
        'Mapa: ventana de tiempo'),
    'The APRS map shows what was heard within this many minutes.': (
        'De APRS-kaart toont wat binnen zoveel minuten gehoord is.',
        'La carte APRS montre ce qui a été entendu dans ce nombre de minutes.',
        'Mapa APRS ukazuje, co bylo slyšet během tolika minut.',
        'Mapa APRS pokazuje to, co usłyszano w ciągu tylu minut.',
        'O mapa APRS mostra o que foi ouvido dentro destes minutos.',
        'La mappa APRS mostra ciò che è stato ascoltato entro tanti minuti.',
        'Карта APRS показывает услышанное за столько минут.',
        'Мапа APRS показує почуте за стільки хвилин.',
        'El mapa APRS muestra lo oído dentro de estos minutos.'),
    'Map: background': (
        'Kaart: achtergrond', 'Carte : fond', 'Mapa: pozadí', 'Mapa: tło', 'Mapa: fundo', 'Mappa: sfondo',
        'Карта: фон', 'Мапа: тло', 'Mapa: fondo'),
    'Off: Maidenhead grid only. Stored tiles: tiles the GUI map already loaded; the browser asks no other server, '
    'nothing is fetched. Fetch: the PoPT computer fetches missing tiles from the tile server of the GUI map '
    '(OpenStreetMap); that server then sees the IP of this computer and which area is looked at. Only after a '
    'confirmation. Own folder: tiles you put into data/map_tiles_web/<z>/<x>/<y>.png yourself; PoPT downloads '
    'nothing. The attribution comes from ATTRIBUTION.txt in that folder. MBTiles file: one file you put to '
    'data/map_tiles_web.mbtiles yourself; PoPT only reads it and downloads nothing. The attribution comes from the '
    'file. The map zooms no further than the folder or the file has tiles.': (
        'Uit: alleen het Maidenhead-raster. Opgeslagen tegels: tegels die de GUI-kaart al laadde; de browser vraagt '
        'geen andere server, er wordt niets opgehaald. Ophalen: de PoPT-computer haalt ontbrekende tegels bij de '
        'tegelserver van de GUI-kaart (OpenStreetMap); die server ziet dan het IP van deze computer en welk gebied '
        'bekeken wordt. Alleen na bevestiging. Eigen map: tegels die u zelf in data/map_tiles_web/<z>/<x>/<y>.png '
        'zet; PoPT downloadt niets. De bronvermelding komt uit ATTRIBUTION.txt in die map. MBTiles-bestand: één '
        'bestand dat u zelf als data/map_tiles_web.mbtiles neerzet; PoPT leest het alleen en downloadt niets. De '
        'bronvermelding komt uit het bestand. De kaart zoomt niet verder dan de map of het bestand tegels heeft.',
        'Désactivé : grille Maidenhead seulement. Tuiles stockées : tuiles déjà chargées par la carte de la GUI ; '
        'le navigateur ne contacte aucun autre serveur, rien n\'est récupéré. Récupérer : l\'ordinateur PoPT '
        'récupère les tuiles manquantes auprès du serveur de tuiles de la carte de la GUI (OpenStreetMap) ; ce '
        'serveur voit alors l\'IP de cet ordinateur et la zone regardée. Seulement après confirmation. Dossier '
        'propre : tuiles que vous placez vous-même dans data/map_tiles_web/<z>/<x>/<y>.png ; PoPT ne télécharge '
        'rien. L\'attribution vient de ATTRIBUTION.txt dans ce dossier. Fichier MBTiles : un fichier que vous '
        'placez vous-même en data/map_tiles_web.mbtiles ; PoPT le lit seulement et ne télécharge rien. '
        'L\'attribution vient du fichier. La carte ne zoome pas plus loin que les tuiles du dossier ou du fichier.',
        'Vypnuto: jen čtvercová síť Maidenhead. Uložené dlaždice: dlaždice, které už načetla mapa GUI; prohlížeč '
        'se neptá jiného serveru, nic se nestahuje. Stahovat: počítač PoPT stáhne chybějící dlaždice ze serveru '
        'dlaždic mapy GUI (OpenStreetMap); ten server pak vidí IP tohoto počítače a prohlíženou oblast. Jen po '
        'potvrzení. Vlastní složka: dlaždice, které sami vložíte do data/map_tiles_web/<z>/<x>/<y>.png; PoPT nic '
        'nestahuje. Uvedení zdroje je z ATTRIBUTION.txt v té složce. Soubor MBTiles: jeden soubor, který sami '
        'uložíte jako data/map_tiles_web.mbtiles; PoPT ho jen čte a nic nestahuje. Uvedení zdroje je ze souboru. '
        'Mapa nepřiblíží víc, než pro kolik má složka nebo soubor dlaždice.',
        'Wyłączone: tylko siatka Maidenhead. Zapisane kafelki: kafelki, które mapa GUI już wczytała; przeglądarka '
        'nie pyta innego serwera, nic nie jest pobierane. Pobieraj: komputer PoPT pobiera brakujące kafelki z '
        'serwera kafelków mapy GUI (OpenStreetMap); ten serwer widzi wtedy IP tego komputera i oglądany obszar. '
        'Tylko po potwierdzeniu. Własny folder: kafelki, które sami umieścicie w data/map_tiles_web/<z>/<x>/<y>.png; '
        'PoPT nic nie pobiera. Atrybucja pochodzi z ATTRIBUTION.txt w tym folderze. Plik MBTiles: jeden plik, który '
        'sami umieścicie jako data/map_tiles_web.mbtiles; PoPT tylko go czyta i nic nie pobiera. Atrybucja pochodzi '
        'z pliku. Mapa nie przybliża bardziej, niż folder lub plik ma kafelki.',
        'Desligado: só a grelha Maidenhead. Mosaicos guardados: mosaicos que o mapa da GUI já carregou; o navegador '
        'não contacta outro servidor, nada é obtido. Obter: o computador PoPT obtém os mosaicos em falta do servidor '
        'de mosaicos do mapa da GUI (OpenStreetMap); esse servidor vê então o IP deste computador e a área vista. '
        'Só após confirmação. Pasta própria: mosaicos que coloca você mesmo em data/map_tiles_web/<z>/<x>/<y>.png; '
        'o PoPT não descarrega nada. A atribuição vem de ATTRIBUTION.txt nessa pasta. Ficheiro MBTiles: um ficheiro '
        'que coloca você mesmo em data/map_tiles_web.mbtiles; o PoPT só o lê e não descarrega nada. A atribuição '
        'vem do ficheiro. O mapa não amplia além dos mosaicos da pasta ou do ficheiro.',
        'Spento: solo la griglia Maidenhead. Tessere salvate: tessere già caricate dalla mappa della GUI; il browser '
        'non interroga altri server, non si scarica nulla. Scarica: il computer PoPT scarica le tessere mancanti dal '
        'server di tessere della mappa della GUI (OpenStreetMap); quel server vede allora l\'IP di questo computer e '
        'l\'area guardata. Solo dopo conferma. Cartella propria: tessere che metti tu in '
        'data/map_tiles_web/<z>/<x>/<y>.png; PoPT non scarica nulla. L\'attribuzione viene da ATTRIBUTION.txt in '
        'quella cartella. File MBTiles: un file che metti tu in data/map_tiles_web.mbtiles; PoPT lo legge soltanto e '
        'non scarica nulla. L\'attribuzione viene dal file. La mappa non ingrandisce oltre le tessere della cartella '
        'o del file.',
        'Выкл.: только сетка Maidenhead. Сохранённые тайлы: тайлы, которые карта GUI уже загрузила; браузер не '
        'обращается к другим серверам, ничего не загружается. Загружать: компьютер PoPT загружает недостающие тайлы '
        'с сервера тайлов карты GUI (OpenStreetMap); этот сервер тогда видит IP этого компьютера и просматриваемую '
        'область. Только после подтверждения. Своя папка: тайлы, которые вы сами кладёте в '
        'data/map_tiles_web/<z>/<x>/<y>.png; PoPT ничего не загружает. Атрибуция берётся из ATTRIBUTION.txt в этой '
        'папке. Файл MBTiles: один файл, который вы сами кладёте как data/map_tiles_web.mbtiles; PoPT только читает '
        'его и ничего не загружает. Атрибуция берётся из файла. Карта не приближается дальше, чем есть тайлы в папке '
        'или файле.',
        'Вимк.: лише сітка Maidenhead. Збережені тайли: тайли, які мапа GUI вже завантажила; браузер не звертається '
        'до інших серверів, нічого не завантажується. Завантажувати: комп\'ютер PoPT завантажує відсутні тайли із '
        'сервера тайлів мапи GUI (OpenStreetMap); цей сервер тоді бачить IP цього комп\'ютера і область, що '
        'переглядається. Лише після підтвердження. Власна тека: тайли, які ви самі кладете в '
        'data/map_tiles_web/<z>/<x>/<y>.png; PoPT нічого не завантажує. Атрибуція береться з ATTRIBUTION.txt у цій '
        'теці. Файл MBTiles: один файл, який ви самі кладете як data/map_tiles_web.mbtiles; PoPT лише читає його і '
        'нічого не завантажує. Атрибуція береться з файлу. Мапа не наближається далі, ніж є тайли в теці чи файлі.',
        'Apagado: solo la cuadrícula Maidenhead. Teselas guardadas: teselas que el mapa de la GUI ya cargó; el '
        'navegador no consulta otro servidor, no se descarga nada. Descargar: el ordenador PoPT descarga las teselas '
        'que faltan del servidor de teselas del mapa de la GUI (OpenStreetMap); ese servidor ve entonces la IP de '
        'este ordenador y la zona que se mira. Solo tras una confirmación. Carpeta propia: teselas que usted mismo '
        'pone en data/map_tiles_web/<z>/<x>/<y>.png; PoPT no descarga nada. La atribución viene de ATTRIBUTION.txt '
        'en esa carpeta. Archivo MBTiles: un archivo que usted mismo pone en data/map_tiles_web.mbtiles; PoPT solo '
        'lo lee y no descarga nada. La atribución viene del archivo. El mapa no amplía más allá de las teselas de la '
        'carpeta o del archivo.'),
    'Off (grid only)': (
        'Uit (alleen raster)', 'Désactivé (grille seulement)', 'Vypnuto (jen síť)', 'Wyłączone (tylko siatka)',
        'Desligado (só grelha)', 'Spento (solo griglia)', 'Выкл. (только сетка)', 'Вимк. (лише сітка)',
        'Apagado (solo cuadrícula)'),
    'Stored tiles only': (
        'Alleen opgeslagen tegels', 'Tuiles stockées seulement', 'Jen uložené dlaždice', 'Tylko zapisane kafelki',
        'Só mosaicos guardados', 'Solo tessere salvate', 'Только сохранённые тайлы', 'Лише збережені тайли',
        'Solo teselas guardadas'),
    'Fetch missing tiles': (
        'Ontbrekende tegels ophalen', 'Récupérer les tuiles manquantes', 'Stahovat chybějící dlaždice',
        'Pobieraj brakujące kafelki', 'Obter mosaicos em falta', 'Scarica le tessere mancanti',
        'Загружать недостающие тайлы', 'Завантажувати відсутні тайли', 'Descargar teselas que faltan'),
    'Tiles from own folder': (
        'Tegels uit eigen map', 'Tuiles du dossier propre', 'Dlaždice z vlastní složky',
        'Kafelki z własnego folderu', 'Mosaicos da pasta própria', 'Tessere dalla cartella propria',
        'Тайлы из своей папки', 'Тайли з власної теки', 'Teselas de carpeta propia'),
    'Tiles from MBTiles file': (
        'Tegels uit MBTiles-bestand', 'Tuiles du fichier MBTiles', 'Dlaždice ze souboru MBTiles',
        'Kafelki z pliku MBTiles', 'Mosaicos do ficheiro MBTiles', 'Tessere dal file MBTiles',
        'Тайлы из файла MBTiles', 'Тайли з файлу MBTiles', 'Teselas de archivo MBTiles'),
    # ------------------------------------------------------------------ web_model hints of the map source
    'folder data/map_tiles_web': (
        'map data/map_tiles_web', 'dossier data/map_tiles_web', 'složka data/map_tiles_web',
        'folder data/map_tiles_web', 'pasta data/map_tiles_web', 'cartella data/map_tiles_web',
        'папка data/map_tiles_web', 'тека data/map_tiles_web', 'carpeta data/map_tiles_web'),
    'file data/map_tiles_web.mbtiles': (
        'bestand data/map_tiles_web.mbtiles', 'fichier data/map_tiles_web.mbtiles',
        'soubor data/map_tiles_web.mbtiles', 'plik data/map_tiles_web.mbtiles',
        'ficheiro data/map_tiles_web.mbtiles', 'file data/map_tiles_web.mbtiles',
        'файл data/map_tiles_web.mbtiles', 'файл data/map_tiles_web.mbtiles',
        'archivo data/map_tiles_web.mbtiles'),
    '{} not checked (no connection to the core).': (
        '{} niet gecontroleerd (geen verbinding met de kern).', '{} non vérifié (pas de connexion au noyau).',
        '{} nezkontrolováno (bez spojení s jádrem).', '{} niesprawdzone (brak połączenia z rdzeniem).',
        '{} não verificado (sem ligação ao núcleo).', '{} non verificato (nessuna connessione al nucleo).',
        '{}: не проверено (нет связи с ядром).', '{}: не перевірено (немає зв\'язку з ядром).',
        '{} sin comprobar (sin conexión con el núcleo).'),
    '{} missing - the map shows the grid only.': (
        '{} ontbreekt - de kaart toont alleen het raster.', '{} absent - la carte montre seulement la grille.',
        '{} chybí - mapa ukazuje jen síť.', '{} brak - mapa pokazuje tylko siatkę.',
        '{} em falta - o mapa mostra só a grelha.', '{} mancante - la mappa mostra solo la griglia.',
        '{}: отсутствует - карта показывает только сетку.', '{}: відсутня - мапа показує лише сітку.',
        '{} falta - el mapa muestra solo la cuadrícula.'),
    '{} not readable - the map shows the grid only.': (
        '{} niet leesbaar - de kaart toont alleen het raster.', '{} illisible - la carte montre seulement la '
        'grille.', '{} nelze číst - mapa ukazuje jen síť.', '{} nieczytelny - mapa pokazuje tylko siatkę.',
        '{} ilegível - o mapa mostra só a grelha.', '{} non leggibile - la mappa mostra solo la griglia.',
        '{}: не читается - карта показывает только сетку.', '{}: не читається - мапа показує лише сітку.',
        '{} no legible - el mapa muestra solo la cuadrícula.'),
    '{} without zoom folders - grid only.': (
        '{} zonder zoommappen - alleen raster.', '{} sans dossiers de zoom - grille seulement.',
        '{} bez složek přiblížení - jen síť.', '{} bez folderów powiększenia - tylko siatka.',
        '{} sem pastas de zoom - só grelha.', '{} senza cartelle di zoom - solo griglia.',
        '{}: без папок масштаба - только сетка.', '{}: без тек масштабу - лише сітка.',
        '{} sin carpetas de zoom - solo cuadrícula.'),
    '{} found.': ('{} gevonden.', '{} trouvé.', '{} nalezeno.', '{} znaleziono.', '{} encontrado.', '{} trovato.',
                  '{}: найдено.', '{}: знайдено.', '{} encontrado.'),
    '{} found, zoom {}-{}.': (
        '{} gevonden, zoom {}-{}.', '{} trouvé, zoom {}-{}.', '{} nalezeno, přiblížení {}-{}.',
        '{} znaleziono, powiększenie {}-{}.', '{} encontrado, zoom {}-{}.', '{} trovato, zoom {}-{}.',
        '{}: найдено, масштаб {}-{}.', '{}: знайдено, масштаб {}-{}.', '{} encontrado, zoom {}-{}.'),
    # ------------------------------------------------------------------ PRIO 100 W3-2: web.sys.net
    'From the network': (
        'Vanuit het netwerk', 'Depuis le réseau', 'Ze sítě', 'Z sieci', 'A partir da rede', 'Dalla rete',
        'Из сети', 'З мережі', 'Desde la red'),
    'Off (this computer only)': (
        'Uit (alleen deze computer)', 'Désactivé (cet ordinateur seulement)', 'Vypnuto (jen tento počítač)',
        'Wyłączone (tylko ten komputer)', 'Desligado (só este computador)', 'Spento (solo questo computer)',
        'Выкл. (только этот компьютер)', 'Вимк. (лише цей комп’ютер)', 'Apagado (solo este ordenador)'),
    'Home network (private addresses)': (
        'Thuisnetwerk (privé-adressen)', 'Réseau domestique (adresses privées)', 'Domácí síť (soukromé adresy)',
        'Sieć domowa (adresy prywatne)', 'Rede doméstica (endereços privados)', 'Rete domestica (indirizzi privati)',
        'Домашняя сеть (частные адреса)', 'Домашня мережа (приватні адреси)', 'Red doméstica (direcciones privadas)'),
    'Public addresses too': (
        'Ook publieke adressen', 'Adresses publiques aussi', 'I veřejné adresy', 'Także adresy publiczne',
        'Também endereços públicos', 'Anche indirizzi pubblici', 'И публичные адреса', 'І публічні адреси',
        'También direcciones públicas'),
    'Who reaches the system web. Off: this computer only (127.0.0.1). Home network: private addresses too (10/8, '
    '172.16/12, 192.168/16, fc00::/7). Public too: every address. Without TLS the sysop password and the contents '
    'cross the network in clear text; the page then never shows secrets. Set only at this computer: remote access '
    'and import never change it.': (
        'Wie het systeemweb bereikt. Uit: alleen deze computer (127.0.0.1). Thuisnetwerk: ook privé-adressen (10/8, '
        '172.16/12, 192.168/16, fc00::/7). Ook publiek: elk adres. Zonder TLS gaan het sysop-wachtwoord en de inhoud '
        'in klare tekst over het netwerk; de pagina toont dan nooit geheimen. Alleen op deze computer in te stellen: '
        'toegang op afstand en import wijzigen het nooit.',
        'Qui atteint le web système. Désactivé : cet ordinateur seulement (127.0.0.1). Réseau domestique : aussi les '
        'adresses privées (10/8, 172.16/12, 192.168/16, fc00::/7). Public aussi : toute adresse. Sans TLS, le mot de '
        'passe sysop et le contenu traversent le réseau en clair ; la page ne montre alors jamais de secrets. Réglable '
        'seulement sur cet ordinateur : l’accès à distance et l’import ne le changent jamais.',
        'Kdo dosáhne na systémový web. Vypnuto: jen tento počítač (127.0.0.1). Domácí síť: i soukromé adresy (10/8, '
        '172.16/12, 192.168/16, fc00::/7). I veřejné: každá adresa. Bez TLS jdou heslo sysopa a obsah sítí '
        'nešifrovaně; stránka pak nikdy neukáže tajemství. Lze nastavit jen na tomto počítači: vzdálený přístup ani '
        'import to nikdy nezmění.',
        'Kto dociera do webu systemowego. Wyłączone: tylko ten komputer (127.0.0.1). Sieć domowa: także adresy '
        'prywatne (10/8, 172.16/12, 192.168/16, fc00::/7). Także publiczne: każdy adres. Bez TLS hasło sysopa i treść '
        'idą przez sieć jawnym tekstem; strona nie pokazuje wtedy nigdy sekretów. Można ustawić tylko na tym '
        'komputerze: zdalny dostęp i import nigdy tego nie zmieniają.',
        'Quem chega ao web do sistema. Desligado: só este computador (127.0.0.1). Rede doméstica: também endereços '
        'privados (10/8, 172.16/12, 192.168/16, fc00::/7). Também público: qualquer endereço. Sem TLS a senha do sysop '
        'e o conteúdo passam pela rede em texto claro; a página nunca mostra então segredos. Só se define neste '
        'computador: o acesso remoto e a importação nunca o mudam.',
        'Chi raggiunge il web di sistema. Spento: solo questo computer (127.0.0.1). Rete domestica: anche indirizzi '
        'privati (10/8, 172.16/12, 192.168/16, fc00::/7). Anche pubblici: ogni indirizzo. Senza TLS la password del '
        'sysop e i contenuti passano in rete in chiaro; la pagina allora non mostra mai segreti. Impostabile solo su '
        'questo computer: l’accesso remoto e l’importazione non lo cambiano mai.',
        'Кто достигает системного веба. Выкл.: только этот компьютер (127.0.0.1). Домашняя сеть: также частные адреса '
        '(10/8, 172.16/12, 192.168/16, fc00::/7). И публичные: любой адрес. Без TLS пароль сисопа и содержимое идут '
        'по сети открытым текстом; страница тогда никогда не показывает секреты. Задаётся только на этом компьютере: '
        'удалённый доступ и импорт никогда это не меняют.',
        'Хто досягає системного вебу. Вимк.: лише цей комп’ютер (127.0.0.1). Домашня мережа: також приватні адреси '
        '(10/8, 172.16/12, 192.168/16, fc00::/7). І публічні: будь-яка адреса. Без TLS пароль сисопа і вміст ідуть '
        'мережею відкритим текстом; сторінка тоді ніколи не показує секретів. Задається лише на цьому комп’ютері: '
        'віддалений доступ та імпорт ніколи цього не змінюють.',
        'Quién llega al web del sistema. Apagado: solo este ordenador (127.0.0.1). Red doméstica: también direcciones '
        'privadas (10/8, 172.16/12, 192.168/16, fc00::/7). También públicas: cualquier dirección. Sin TLS la '
        'contraseña del sysop y el contenido pasan por la red en texto claro; la página nunca muestra entonces '
        'secretos. Solo se ajusta en este ordenador: el acceso remoto y la importación nunca lo cambian.'),
}


def text(pair, lang: int) -> str:
    """ (DE, EN) in language lang (PoPT index: 0 DE, 1 EN, 2..10 = TR); a text without an entry: EN """
    if not pair:
        return ''
    if lang == 0:
        return pair[0]
    if isinstance(lang, int) and 2 <= lang < 2 + LANGS:
        tr = TR.get(pair[1])
        if tr:
            return tr[lang - 2]
    return pair[1]


def from_en(en: str, lang: int) -> str:
    """ the English text of the schema in language lang (2..10 from TR); EN for 1 and for a text not in TR """
    if isinstance(lang, int) and 2 <= lang < 2 + LANGS and en in TR:
        return TR[en][lang - 2]
    return en
