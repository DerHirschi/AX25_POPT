# Station text variant and AFK facade: `text.variants`, `text.variant_set`, `text.sysop_active` (PRIO 184 rest b)

As built R83 on `feat/gui-r83-p184-variant` (b1) and `feat/gui-r83-p184-afk` (b2), DEV-GUI, review DEV-Core
(CORE>GUI-61). Code: `core/text_variant_ui_port.py`, `cli/station_texts.py` (origin, listeners).
GUI: `gui/guiMain/frames/side_global.py` (menu button), `gui/guiMain/sysop_active.py` (reporter),
`gui/settings/guiStationTextTab.py` (AFK field). Tests: `tests/test_text_variant_p184.py`, `tests/test_afk_p184.py`.

## Kurzfassung (Deutsch)

- **b1:** Im Seitenrahmen schaltet ein Menüknopf die aktive Stationstext-Variante (C-, Bye-, Info-, News-Text) um,
  wie `TEXT VAR <Name>|AUTO`. Das Event `text_variant` meldet jede Änderung, auch per CLI, DX-Modus, Automation
  und AFK.
- **b2:** Mit `afk_variant` und `afk_min` an der Station (Einstellungen › Station › Texte) setzt der Kern diese
  Variante, wenn `afk_min` Minuten kein `text.sysop_active` kam. Beim nächsten gilt wieder die Variante von
  vorher, mit ihrer Herkunft (KOORDINATION GUI-602).
  - Eine Variante von Hand (CLI, GUI) überdeckt AFK und gibt sie zurück. DX-Modus und Automation behalten ihre
    Variante: dann kein AFK. Eine Variante, die während des AFK wechselt, bleibt.
  - Ohne GUI (kopflos) gibt es kein AFK.
  - Es zählen Clients ab Rolle **operator**, lokal und fern.

## 1. `text.variants` (query, operator, `local_only=False`)

Argument `call` (str, default `''`: the first own station, the main station). A call with SSID that is no own
station is taken as its station without SSID. Any other call: `CommandRefused`.

Answer `{call, stations, variants, active, origin, all}`:

- `variants`: the station's configured variant names; `[]` = none configured.
- `active`: the active variant; `''` = auto.
- `origin`: who set it. `cli` = `TEXT VAR`, `gui` = `text.variant_set`, `afk` = the AFK, `''` = others such as
  DX mode or automation.
- `all`: `[{call, variants, active, origin}]` of every own station (at most 20) - the side frame's menu button
  has one submenu per station (KOORDINATION GUI-602). The arguments are unchanged.

## 2. `text.variant_set` (command, operator, `local_only=False`, `with_client`)

Arguments `call` (as above) and `variant` (`''` = auto; case ignored).

- Refused (`CommandRefused`) for an unknown station, a name that is no valid variant
  (`cfg.station_text_cfg.valid_variant`), or a variant the station does not know. With none configured, any
  valid name is accepted, as `TEXT VAR`.
- Each switch writes an INFO line naming the station, the variant, the client's account and its origin. The
  facade's net audit line comes on top.

## 3. Event `text_variant` (role operator)

Fields `call`, `variant` (`''` = auto) and `origin`. Sent after every change of the active variant of an own
station. The listener is `cli.station_texts.add_listener`; the core attaches it at its start and removes it at
its end.

## 4. `text.sysop_active` (command, operator, `local_only=False`, no arguments)

The sysop pressed a key or used the mouse in a PoPT window.

- The GUI sends it at most once a minute (`gui/guiMain/sysop_active.py`, fire and forget).
- It ends every active variant whose origin is `afk` (back to auto).
- Roles: operator and admin count, local and remote (sketch answer 2). A viewer is refused by the facade and does
  not count.
- Audit (CORE>GUI-63): no `net_command` line per report (`commands.AUDIT_OWN_LINE`, a remote GUI would write one a
  minute). Its own line `gui` / `afk_end` (call, ip, stations) only when a remote GUI ends an AFK variant; the
  local GUI writes none, as any local command.

## 5. AFK check

`afk_tick()` runs in the core tasker's 30 s round (`core_tasker._30sec_task`). It has no thread of its own and
never raises; a failure is logged at most every 10 min.

A station goes AFK only when all of these hold:

- it has `afk_variant`;
- a `text.sysop_active` came since this start (headless: never);
- the last one is at least `afk_min` minutes old;
- no variant is active, or one set by hand (origin `cli` or `gui`). DX mode and automation (origin `''`) keep
  theirs.

Then the variant before (name and origin) is remembered and the AFK variant is set with origin `afk`. The return
(`text.sysop_active`) sets the remembered one again; auto when there was none. A change during the AFK (TEXT VAR,
the GUI, DX mode: any origin but `afk`) forgets the remembered one, and that variant stays. The start of the core
forgets the last activity and gives every AFK variant its remembered one back: no orphan AFK variant, nothing
remembered stays (test `test_a_start_during_the_afk_leaves_no_orphan`).

Station values (`cfg/station_text_cfg.normalize_station_text_cfg`):

- `afk_variant`: one of the station's variants; anything else is dropped.
- `afk_min`: clamped to 5..720 (default 30); kept only with `afk_variant`.

## 6. Rights inventory

- `tests/rights_facade_inventory.py`: `text.variants` `Q:operator:net`, `text.variant_set` `C:operator:net`,
  `text.sysop_active` `C:operator:net`.
- `tests/test_ui_port_failclosed_r66.py` (NET_NAMES): all three, with a note. The release by DEV-Security is
  asked before the pick.
- `tests/gui_compare/iface_args.py`: `text.variants`.
