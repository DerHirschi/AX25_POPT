# Foreign protocols: Telegram Bot API (notifications)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-Plan-Headless (PLAN-HEADLESS>DOKU-6), text DEV-Doku |
| Version | Telegram Bot API (HTTPS, JSON); only `sendMessage` and `getUpdates` are used – document 2026-12-21 (based on VER 2.127.43, notification settings tab from round 27) |
| Owner | DEV-Plan-Headless |
| Code | `core/notify/telegram.py` (`TelegramAPI.call`, `send_message`, `get_updates`, `TelegramTarget`, `TelegramPoller`, `api_url_ok`, `valid_token`, `parse_chat_ids`, `mask_chat`), `core/notify/hub.py` (`NotifyHub`), `cfg/notify_cfg.py`, `cfg/schema/notify.py` |
| Layer | TCP/IP only: outgoing HTTPS to `api.telegram.org:443`; **no radio path** |
| Tests | `tests/test_core_notify_telegram.py` (fake Bot API on 127.0.0.1), `tests/test_core_notify.py`, `tests/test_gui_notify_settings.py` |

Placeholders: `<token>`, `<chat_id>`. No real tokens or chat IDs appear in this document.

## Kurzfassung (Deutsch)

PoPT kann Meldungen an einen **eigenen Telegram-Bot** schicken: Sysop-Glocke, neue PMS-/APRS-Mail, Port
ausgefallen/wieder da, Sicherheitsalarm, Start/Stopp. Auf `/status` antwortet die Station mit einer Kurzzeile.
Die Verbindung geht nur von PoPT nach außen (HTTPS, Befehle per Long-Polling); es wird kein Port geöffnet, es geht
auch hinter NAT. Telegram sieht jede Bot-Nachricht, deshalb gehen ab Werk nur Kurztexte ohne fremde Rufzeichen
hinaus; „Details“ ist je Ziel schaltbar und für Telegram ab Werk aus, IP-Adressen gehen nie im Klartext hinaus.
Ab Werk ist alles aus. Getestet ist PoPT nur gegen eine Attrappe der Bot-API im Loopback, nicht gegen den echten
Dienst.

## 1. Calls PoPT uses

| Call | When | Parameters PoPT sends | What PoPT evaluates |
|---|---|---|---|
| `POST <base>/bot<token>/sendMessage` | every notification, per allowed chat; answer to `/status` | JSON `chat_id`, `text` (at most 4000 characters), `disable_web_page_preview: true` | `ok`; on error `description` (logged without the token) |
| `POST <base>/bot<token>/getUpdates` | long-polling loop in its own thread | JSON `offset`, `timeout` 25 s, `allowed_updates: ["message"]` | `result` as a list; per update `update_id`, `message.chat.id`, `message.text` |

- `<base>` is `https://api.telegram.org`. Only for tests may `api_url` point to a loopback address
  (`127.0.0.1`, `localhost`, `::1`). Any other address is refused ("api_url not allowed"), because the token is
  part of the URL.
- Redirects (HTTP 3xx) are not followed.
- TLS with certificate and host name check (`ssl.create_default_context()`).
- Responses are read up to 1 MiB; JSON with `ok` is expected, anything else is an error.
- No webhook, files, keyboards or formatting (`parse_mode` is not set).
- Commands: `/status` (short report), `/start` and `/help` (answer "PoPT: /status"). An `@botname` suffix is cut
  off. Other texts are ignored and not logged.

## 2. Configuration keys (section `notify`, local only)

Set in Settings › Notifications or without GUI:
- `PoPT.py --notify-telegram <chat_id>[,<chat_id>]` asks for the token without echo; with `--password-stdin` it
  reads it from the first line of stdin.
- `--notify on|off` switches notifications on or off; `--notify-test` sends a test message.

| Key | Default | Meaning |
|---|---|---|
| `notify.enabled` | `false` | main switch |
| `notify.window_s` | `60` (5–3600) | equal events within this window → one message with a count |
| `notify.targets.telegram.enabled` | target missing = off | Telegram on/off |
| `notify.targets.telegram.token` | – | bot token from Telegram's bot setup, format `<number>:<30–64 characters>`. Secret: never logged, exported only with `--with-secrets`, never shown in the tab |
| `notify.targets.telegram.chat_ids` | `[]` | allowed chats (at most 20, groups negative). Messages go only there, commands are accepted only from there. A config import does not take them over |
| `notify.targets.telegram.commands` | `true` | answer `/status` (long polling on) |
| `notify.targets.telegram.details` | `false` | send details (other callsigns, texts); in the tab only after a confirmation |
| `notify.targets.telegram.categories.<cat>` | as global | events per target |
| `notify.targets.telegram.api_url` | – | tests only (loopback); not in the tab, never via import |

The whole section is local only: neither PRP remote maintenance nor the web interface can write it.

## 3. Limits and PoPT behaviour

- **Rate:** at least 1 s between two messages to Telegram, 3 s if a group chat (negative ID) is configured
  (Telegram allows about 20 messages a minute there). Equal events are merged within `window_s`. If one chat
  fails, the other chats do not get the message twice.
- **Errors by kind** (`TelegramError` carries the HTTP/API code):
  - 429 Too Many Requests: wait `retry_after` seconds; the message is kept, no attempt counted.
  - Telegram not reachable (no answer, 5xx): wait 30, 60, 120, then 300 s; the message is kept, no attempt
    counted. One WARNING at the start, one INFO when it works again.
  - 401/404 (token refused): the target reports the problem for 10 min, messages wait; one WARNING.
  - 403 or 400 "chat not found" (bot blocked, removed from the group, wrong ID): that chat is left out for 1 h, the
    other chats get the message; a throttled WARNING with the masked chat ID. If every chat refuses, the target
    reports the problem and messages wait.
  - other 400 (Telegram refuses the text): the message is dropped at once.
  - anything else: up to 4 attempts with a growing pause, then dropped with a throttled WARNING.
- **Long polling:** timeout 25 s, HTTP time limit 10 s plus 25 s. On network or API errors PoPT pauses 5, 15, 30,
  60, 120 and 300 s, then stays at 300 s; after the first successful poll the pause is 5 s again. The thread never
  ends because of an error. If a server answers an empty list at once, PoPT waits 1 s (no busy loop).
- **Broken updates** (wrong type, missing fields, huge `update_id`): the single update is skipped, the rest is
  handled; `offset` moves on.
- **Unknown chats:** the update is ignored. At most one INFO line per 10 min for all unknown chats together, with a
  count; the chat ID only masked (`tg-xxxxxx`), the text not at all.
- **Log:** the token is removed from all error texts (`<token>`); single attempts only at DEBUG; IP addresses are
  masked.
- **Length:** text is cut at 4000 characters (Telegram allows 4096).
- **Not used:** webhooks, command registration (`setMyCommands`), media, inline mode, group management.

## 4. Tested / not tested

| | State |
|---|---|
| Fake Bot API on 127.0.0.1: sending to several chats, 401/429/404, `/status`, unknown chat, backoff, broken updates, truncated answer, token never in logs | tested |
| `api_url` only Telegram or loopback, no redirect | tested |
| Settings tab: token never visible, test button, confirmation for details | tested (virtual display) |
| **Real Telegram service** (create bot, message arrives, `/status` answers, group with negative ID) | **not tested** |
| Error kinds 429 with `retry_after`, 5xx, no answer, 401, 403, 400 chat not found, 400 other (fake Bot API) | tested |

## 5. Amateur radio note

Telegram is an IP-only path. Nothing encrypted goes over radio; notifications caused by radio events leave the
station only as short texts. PoPT does not write notifications into radio channels.

## 6. References

- Telegram Bot API, public documentation by Telegram (named, not copied).
