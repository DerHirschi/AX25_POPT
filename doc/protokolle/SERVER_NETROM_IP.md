# PoPT servers over the NET/ROM IP (PRIO 105)

| | |
|---|---|
| Status | **built in R71** (PRIO 105): core with config, router rule, helper "second listener", status and setup check (DEV-Core); telnet per telnet port (0b7097aae, DEV-Core), POP3 / NNTP / SMTP (DEV-BBS) and web BBS `/lite` (DEV-Web) as second listeners; GUI section "Server über NET/ROM-IP" on Routing › Configuration › IP (`gui/routing/tab_config.py`). Off by default. User decisions (via KOORDINATION, 2026-12-27): N184 - no remote GUI and no system web over the NET/ROM IP, no switch; telnet, POP3, NNTP, SMTP and web BBS `/lite` in plain text with a warning; N185 - `popt0` set up on the test computer ws2; N186 - web BBS `/lite` with login and warning, as telnet. Security (SECURITY-454): variant A ok, MUSS 1 / MUSS 2 / SOLL in §4, §6. DEV-Web `/lite` approved as its own step after the helper |
| Version | – (plain IPv4/TCP over NET/ROM, RFC 791/793; no PoPT-own format) |
| Owner | DEV-Core (core, telnet), DEV-Web (`web.bbs`), DEV-BBS (POP3, NNTP, SMTP) |
| Code | `core/routing/ip/ip_config.py` (`servers`, `allowed_nets`, `SERVER_NAMES`, `server_name_ok`, `norm_net`), `core/routing/ip/ip_servers.py` (the helper), `core/routing/ip/ip_router.py` (rule 4), `core/routing/ip/ip_service.py` (`kernel_ip`, `kernel_host_only`, snapshot), `core/routing/ip/ip_view.py` (status lines), `core/routing/admin.py` (`ip_set_server`, `ip_set_allowed_nets`), `core/core_tasker.py` (`_netrom_ip_servers_task`, every 10 s; `_ftp_task` makes the FTP servers once, PRIO 145), `core/wizard/setup_check.py` (`_check_netrom_ip`) |
| Layer | IPv4 over NET/ROM (PID 0x0C) and AX.25 (PID 0xCC) to the Linux TUN `popt0` (KERNELIF); TCP from the host's stack |
| Reference | TNN manual KERNELIF / IPROUTE; `netrom_popt_deviations.md` §3.6; RFC 1812 5.2.7.1 (ICMP 3/13) |
| Tests | `tests/test_netrom_ip_servers_r71.py` (false kernel interface, no TUN), `tests/test_netrom_ip_popt0_integ_r71.py` (the real `popt0` on ws2, else skipped) |

Placeholders: own IP `10.0.0.1/24`, host side of the TUN `10.0.0.2/32`, the host's LAN `172.16.0.0/16`, ports from
10093.

## Kurzfassung (Deutsch)

PoPT ist heute über NET/ROM nur IP-Router: an die eigene IP geht nur ICMP. Damit Funkstationen die Server von PoPT
(BBS-Webseite, Telnet, POP3/NNTP/SMTP) über IP erreichen, hört jeder Server auf Wunsch zusätzlich auf der
Host-Seite des TUN `popt0` (`ip.kernel.ip`). Den TCP-Teil macht der Linux-Kernel; die Absender-IP bleibt echt.

- Jeder Server hat einen eigenen Schalter, ab Werk aus. Fern-GUI und System-Web bekommen **keinen** Schalter (F1).
- Ein Server nimmt nur Absender aus `allowed_nets` an, leer heißt: das eigene Netz `my_ip/my_bits`. Loopback nie.
- „Lokal“ bleibt Loopback. Eine Verbindung über `popt0` ist nie lokal.
- Ist ein Server an, lässt der Router aus NET/ROM und AX.25 ins Kernel **nur** `ip.kernel.ip` durch, nie das
  LAN dahinter (ICMP 3/13).
- Fehlt `popt0`, wartet der zweite Listener und versucht es alle 10 s neu.
- „Einrichtung prüfen“ warnt: Kernel aus oder ohne Adresse, Host-Seite nicht /32, keine Netze, IP-Forwarding des
  Rechners an, Server ohne Port. Sie meldet auch, wenn der Rechner keine Route ins Funknetz über `popt0` hat
  (für den FTP-Client).
- IP über AX.25 (PID 0xCC auf einem AX.25-Port) hat je Server einen eigenen Schalter `ax25`. Für FTP ist er ab Werk
  aus, die älteren Server behalten beide Wege (F5).
- Der FTP-Client von PoPT bekommt über `ip_servers.client_port` einen reservierten Port. Der Router lässt Antworten
  dorthin nur von genau dieser Gegenstelle durch, bis zur Freigabe.

## 1. Why the kernel stack

PoPT has no TCP of its own. KERNELIF already hands IPv4 datagrams between NET/ROM and the TUN `popt0` (Linux only,
no NAT). The host's TCP stack therefore serves a socket bound to `ip.kernel.ip` directly; a server needs only a
second listener there. A TCP of PoPT's own with a bridge to 127.0.0.1 was rejected: a large build, and every
connection would look local to the server (sketch §2, KOORDINATION 2026-12-27).

## 2. Configuration (`routing['ip']`)

| Key | Type | Default | Meaning |
|---|---|---|---|
| `servers` | `{name: {on, port, ax25}}` | `{}` | servers on the NET/ROM IP. `on` only with `True`. `ax25` (FILETRANSFER>CORE-5, F5): also over IP over AX.25, only with `True`; missing: off for `ftp`, on for the older servers (as before); `ip_set_server(name, on, port, ax25)`, an import sets it file AND local, always written, the routing window keeps it when a port changes. Names: `web.bbs`, `pop3`, `nntp`, `smtp`, `ftp` (PRIO 145, `doc/protokolle/ftp_ipoax25.md`), `telnet.<port id>` (0–255). Any other name (`web.gui`, `web.sys`, …) is dropped when read |
| `allowed_nets` | list of `a.b.c.d/bits` | `[]` | senders a second listener takes; normalized (host bits cleared), at most 32, duplicates dropped. Empty: `my_ip/my_bits`; without `my_ip` nobody |
| `kernel.ip`, `kernel.bits` | (KERNELIF) | | the address the second listeners bind to; `/32` recommended (setup check) |

Setters: `RoutingAdmin.ip_set_server(name, on=None, port=None)` (refuses unknown names and ports outside 0–65535),
`RoutingAdmin.ip_set_allowed_nets(nets)` (refuses what is no net). Both through `_change_ip`, so they take effect
without a restart. The whole `routing` section stays local only (L17) below admin. A network admin of the remote
GUI (N172) may set it over `cfg.set`; what opens a server on the NET/ROM IP (`net_admin.routing_widened`: a server
on, its `ax25` on, the port of a server that is on, any change of `ip.kernel`, an allowed net added or the list
emptied) needs the step-up `switch` and gives the notice, as an endpoint (SECURITY>CORE-126); off and narrower are
free. The rest of `routing.ip` is fail-closed the same way (SECURITY>CORE-129): `ip`/`arp` of a port on (a missing
entry is on), an entry of `no_ip_links` removed, a limit up, a route or ARP entry added or changed, any change of
`my_ip` / `my_bits`, and any key not classed in `net_admin` (`ROUTING_IP_*`; a test holds every key of
`getNew_ip_cfg` against the lists).
Config import (`cfg/cfg_transfer._routing_import_rules`): a server switch from a file stays on only if it was on
locally (file AND local). The server ports, the whole `ip.kernel` (address, bits, device; `enabled` file AND
local) and `allowed_nets` always stay local (a
server new in the file gets port 0; no host address from the file) - a foreign file never opens a server, never
moves an open port and never points the kernel side into the LAN (SECURITY>CORE-79, Testwache MUSS 1/2).

## 3. The helper (`core/routing/ip/ip_servers.py`)

- `target(name)` -> `((kernel.ip, port), '')` or `(None, reason)`. Reasons: `unknown_server`, `switch_off`,
  `no_port`, `kernel_off`, `no_kernel_ip`, `not_linux`, `no_device`.
- `SecondListener(name, open_fn, close_fn)`: `open_fn(addr, port)` binds and listens (quickly, it runs in the core
  tasker) and returns a handle for `close_fn`. States `off`, `waiting`, `listening`, `error`:
  - switch off or a config gap (`no_port`, `unknown_server`): `off`;
  - switch on, but the kernel interface off, without address or `popt0` missing: `waiting`;
  - `open_fn` raises `OSError` (the address is not there yet, EADDRNOTAVAIL): `waiting` / `bind`, again after 10 s;
  - any other exception: `error` / `open_failed`, logged with traceback, again after 10 s;
  - a changed port or address closes and binds again; one name holds one listener (a new one stops the old).
- `DataListener(owner, port, open_fn, close_fn)` (PRIO 145, FILETRANSFER>CORE-4): a data port of a server (the
  passive FTP data connection) on `kernel.ip`. It binds only while the owner's `SecondListener` listens, on the
  owner's address, and closes when the owner stops (at once) or no longer listens (on the next tick). Refused
  (`error`, one WARNING): port outside 1024–65535 (`no_port`, never a system port; SECURITY>CORE-123 KANN 1), the owner's port or a port of another listener
  (`port_taken`), more than `DATA_PORTS_MAX` (4) per owner (`too_many`). Same states and interface as
  `SecondListener` (`start`, `stop(forget)`, `tick`, `snapshot`). Who may connect there is the server's decision
  (FTP: only the sender of the control connection while a passive command waits, 60 s).
- `listening_ports()` counts the data ports too; `data_ports_listening()` gives only those whose owner listens.
- `tick_all()` runs every 10 s from the core tasker and never raises; it ticks the owners first, then the data
  ports.
- `peer_allowed(ip)` / `is_netrom_ip_peer(ip)`: only a sender in the allowed nets, also without a server on
  (KERNELIF alone lets radio reach the host; the security engine uses `is_netrom_ip_peer` for its protect list,
  SECURITY>KOORDINATION-463); loopback, `0.0.0.0`, `::` and
  garbage never; IPv4-mapped IPv6 counts as IPv4. A config that cannot be read refuses (fail-closed).
- `refuse(service, ip, name)`: the server closes the connection and reports `not_whitelisted` (detail
  `netrom_ip`) on its own security line. Bans and rates stay with the server's security as today.
- `unsent_bytes(sock)`: bytes the host's TCP has not sent yet (Linux `SIOCOUTQ`), `-1` when not known. A server
  starts its idle clock when the answer is out (a 30 KB answer takes minutes at 1200 Bd; BBS>CORE-19).
- A server with its own manager (DEV-BBS) may make `open_fn` its own start of the second instance: the helper's
  retry every 10 s is then the "`popt0` is there" hook; `reason` `no_device` says the TUN is missing.
- `state()`: the kernel interface, `host_only`, the effective nets, the switches and every listener. It holds
  addresses: **local only**, never in a remote snapshot.

A server uses it so (sketch for DEV-Web / DEV-BBS, not built here):

```python
li = ip_servers.SecondListener('pop3', lambda addr, port: self._listen(addr, port), lambda s: s.close())
li.start()
# in accept: if not ip_servers.peer_allowed(peer_ip): ip_servers.refuse('pop3', peer_ip, 'pop3'); close
```

## 4. Router rule

While any server is switched on (`IpService.kernel_host_only()`), a datagram that comes from NET/ROM or an AX.25
port and whose route leads to `KERNEL` passes only so (`IpRouter._kernel_refused`):

| Datagram | Result (drop reason) |
|---|---|
| destination not `ip.kernel.ip` (the LAN behind the host) | refused (`kernel_not_host`) |
| ICMP to `ip.kernel.ip` | passes (ping, errors) |
| TCP to `ip.kernel.ip`, destination port of a switched-on server whose second listener listens now (`ip_servers.listening_ports()`) | passes |
| TCP to `ip.kernel.ip`, a data port of such a server that listens now (`ip_servers.data_ports_listening()`, PRIO 145) | passes |
| the same from an AX.25 port (IP over AX.25), the server's `ax25` off (data ports: their owner's) | refused (`kernel_way_off`) |
| TCP to `ip.kernel.ip`, a client port reserved by `ip_servers.client_port` (below), from its one remote end ip:port | passes, on either way |
| TCP to `ip.kernel.ip`, an accepted data connection (`ip_servers.data_conn_open`, GCV-116: the listener closes at the accept) from its remote end ip:port, no new SYN | passes until the transfer ends |
| TCP to another port (a host server bound to all addresses, ssh …), or a switched-on port whose listener does not listen | refused (`kernel_port_shut`) |
| a later fragment (no TCP header) or a TCP header under 4 bytes | refused (`kernel_fragment`) |
| any other protocol (UDP …) | refused (`kernel_not_tcp`) |

Client ports (FILETRANSFER>CORE-5, `ftp_ipoax25.md` §13.2): `ip_servers.client_port(owner, remote_ip,
remote_port)` lends a port of `CLIENT_PORTS` (30400–30415, below the Linux ephemeral range) for exactly one remote end
and returns a `ClientPort` (`.port`, `release()`, idempotent; lent round robin, so a port just freed rests in
TIME_WAIT, FILETRANSFER>CORE-7), or `None` (a bad address or port, all taken - a
throttled WARNING). Never a port a listener or data listener holds. A reservation older than `CLIENT_PORT_MAX_S`
(6 h) passes no more (`client_port_ok`) and is freed at the next request (a WARNING).
`client_ports()` gives `[(owner, port)]` for the status, no
addresses. The client binds its socket to `kernel.ip` and that port.

Refused: ICMP destination unreachable, code 13 (administratively prohibited, RFC 1812 5.2.7.1), counted in
`ipOutDiscards` and in the drop list. The port rule (SECURITY-454 MUSS 1) closes the gap DEV-BBS found (BBS>CORE-19 a): a server whose
normal listener binds to all addresses would otherwise be reachable on `ip.kernel.ip` without switch and filter.
Datagrams PoPT sends itself (`LOCAL`) are not touched. Without a server switched on, KERNELIF routes as before (TNN
behaviour).

The host's own IP forwarding (`/proc/sys/net/ipv4/ip_forward = 1`) could still pass the host side on; the setup
check warns about it (§5). PoPT never changes it.

## 5. Status and setup check

- `KERNELIF` status (`ip_view.show_kernel_status`) lists, when a server is on, each server with port and listener
  state.
- `IpService.snapshot()` carries `servers` and `allowed_nets` (local routing view).
- "Check the setup" (`setup_check._check_netrom_ip`), only when a server is on, all warnings:
  `wz_ck_nrip_kernel_off`, `wz_ck_nrip_bits` (host side not /32), `wz_ck_nrip_no_nets`, `wz_ck_nrip_wide_net`
  (an allowed net wider than /8), `wz_ck_nrip_no_port`, `wz_ck_nrip_low_port` (a system port under 1024). `wz_ck_nrip_forward` (host IP forwarding on, read from
  `/proc`) already when the kernel interface is on, also without a server (SECURITY>CORE-79). `wz_ck_nrip_no_route`
  (info, FILETRANSFER>CORE-5): the kernel interface on, but `/proc/net/route` has no route over its device - the
  PoPT FTP client (a host socket) reaches no station; the text names only the device, with the example
  `ip route add a.b.c.d/bits dev <dev>`. Only read; not known (no `/proc`): nothing said. Texts in 11 languages; only server names and
  bit counts in them, never addresses.

## 5a. Senders over radio (SECURITY-454 MUSS 2, SOLL)

- No protect list, no LAN or private-net exception for a sender over `popt0`, also when the NET/ROM net is a
  private one (10.x, 172.16.x). `peer_allowed` has none: only `allowed_nets` / the own net. Every security report
  of a second listener goes through `ip_servers.report()` and carries `via='netrom_ip'`; the security system
  leaves out its protect list for such a report (engine part: DEV-Security, `report` / `login_wait_ip` /
  `is_protected` with `via`). Until that is built, a server must not ask `is_protected()` for such a sender.
- A sender address over radio is unproven (anyone can send it). Default limits of a second listener
  (`ip_servers.ConnGate`): 2 connections at once, 1 per sender, 6 new connections per sender and minute.
- No login with admin or sysop rights over radio: `ip_servers.role_allowed(role)` is False for them; the server
  refuses such a login (after the password check, with the same answer as a wrong password).

## 6. Rules for the servers (for DEV-Web, DEV-BBS, telnet)

1. The second listener binds only on `ip.kernel.ip`, never `0.0.0.0`.
2. Before any protocol byte: `peer_allowed(peer)` and `ConnGate.enter(peer)`, else `refuse()` and close.
   Every security report through `ip_servers.report()` (§5a).
3. A connection over the NET/ROM IP is never local: `is_local()` / `is_loopback()` stay loopback only.
4. Timeouts for radio: at 1200 Bd a TCP segment of 196 bytes needs several seconds; session timeouts are the
   server's choice (DEV-BBS / DEV-Web), not shorter than 120 s idle.
5. `web.bbs` over the NET/ROM IP serves only a slim view (DEV-Web `/lite`, its own step), with login and the
   warning "passwords go over radio in plain text", as telnet (N186).
6. No TLS on the radio side (N184): the second listener offers no STLS / STARTTLS (CAPA, EHLO, CAPABILITIES);
   `allow_plain` is fixed there; the warning on the settings page and in the help. No remote GUI and no system web
   over the NET/ROM IP (no switch).
8. No admin or sysop login (§5a).
7. A later PoPT FTP server (idea list) joins the same way.

## 6a. Telnet (built, DEV-Core)

`ax25/ax25_ports/telnet/telnet_server.py`: each telnet port has the server name `telnet.<port id>`
(`routing.ip.servers`). With the switch on, `TelnetServer.start()` makes a `SecondListener`; its socket is bound in
the core tasker and registered in the server's own selector by the server thread (jobs queue), so sessions, login,
bans and the access log stay the same as on the normal listener.

- Before the login dialog: `peer_allowed` (else access log `rejected netrom_ip`, `ip_servers.refuse('telnet', …)`,
  closed without a word) and `ConnGate.enter` (else `Too many connections` and `rejected limit_radio`).
- The first line is the warning `*** Over radio: password and text go in plain text, readable by anyone. No sysop
  login.`
- A login whose call has sysop rights (the routing sysop right, as for the guest rule) is refused over radio
  with `Login incorrect.` (access log `rejected radio_sysop`); on the normal listener nothing changes.
- The switch off, a new port or `stop()` close the second listener; the normal listener is never touched.
- Tests: `tests/test_telnet_netrom_ip_r71.py` (kernel.ip on 127.0.0.1 through the false kernel interface).

## 7. Limits

MTU of `popt0` 236 (KERNELIF), MSS 196. About 50–80 B/s at 1200 Bd, 400–700 B/s at 9600 Bd. Linux only (TUN);
on other systems `target()` says `not_linux`.

## 8. Tests

`tests/test_netrom_ip_servers_r71.py`, without a TUN (a false kernel interface through `ip_servers.set_provider`
and a false server): config (default off, no switch for `web.gui`/`web.sys`, nets), senders (own net, allowed
nets, never loopback, fail-closed), listener (binds on `kernel.ip`, waits for `popt0`, retry after a bind error,
server fault, rebind, switch off), setup check, router rule (kernel.ip passes, LAN refused with ICMP 3/13, other
ports / UDP / fragments refused, ICMP passes, own datagrams and no server unchanged), `unsent_bytes`, limits (`ConnGate`, `role_allowed`), no private exception, `via` on every report.

`tests/test_netrom_ip_popt0_integ_r71.py` with the real `popt0` (ws2: `172.16.105.1/24`, user of the test runs;
`SUITE_PI=ws2 suite.sh discover -s tests -t . -p "test_netrom_ip_popt0*.py"`). Skipped where `popt0` or the
address is missing; a file lock keeps parallel slots apart. A SYN from a radio sender gets the host's SYN-ACK, the
accepted peer is the radio address (no NAT); a host server on `0.0.0.0` and a stopped listener stay shut; ping to
the host side answers. Counter-check: without the router rule the host server on `0.0.0.0` answers from radio.
