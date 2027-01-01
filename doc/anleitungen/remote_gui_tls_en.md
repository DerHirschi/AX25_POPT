# TLS for the remote GUI: make your own certificate and key

With TLS, password and content between the remote GUI and the station are encrypted. PoPT needs two files on the
computer of the **station**:

- `cert.pem` – the certificate (public, anyone may see it)
- `key.pem` – the private key (secret, readable by you only, never pass it on)

A certificate authority (Let's Encrypt or similar) is **not** needed. The remote GUI checks the certificate by its
**fingerprint** (SHA-256): at the first connect it shows it, you compare it with the one the script below prints,
and confirm. From then on the remote GUI keeps it per station. If it changes unexpectedly later, it warns and does
not connect.

You can use the same pair for BBS-Web, System-Web and the mail server (STARTTLS/STLS) too (section "System web"
below).

Without TLS it works as well, best only when the path is protected already (SSH tunnel, VPN). Safest is to keep the
access on `127.0.0.1` for that and reach it through an SSH tunnel (`ssh -L 10083:127.0.0.1:10083 <station>`, then
connect to `127.0.0.1`). Another address without TLS is accepted with a clear text warning: password and contents
then go through the network unencrypted, also from and to public addresses. Passwords and addresses stay masked as
`***` in the remote GUI as long as the switch "Secrets without TLS" (Settings › Remote GUI) is off; a login from a public address is
audited, and the remote GUI asks before it connects without TLS to a public address. Recommended are still TLS, a
VPN or an SSH tunnel.

German version: `doc/anleitungen/fern_gui_tls.md`.

## 1. Make the certificate

The scripts are in `doc/Scripts/tls/`. They never overwrite an existing pair.

### Linux (Raspberry Pi too) and macOS

```bash
sh doc/Scripts/tls/tls_schluessel.sh
```

Creates `~/popt_tls/cert.pem` and `~/popt_tls/key.pem` (folder 0700, key 0600) and prints the fingerprint.
Another folder: `sh doc/Scripts/tls/tls_schluessel.sh /path/to/folder`.
Needs only `openssl` (Linux: package `openssl`, mostly installed already; macOS: always there).

Show the fingerprint again later:

```bash
sh doc/Scripts/tls/tls_schluessel.sh --zeigen
```

### Windows

In PowerShell 7 (`pwsh`):

```powershell
pwsh -File doc\Scripts\tls\tls_schluessel.ps1
```

Creates `%USERPROFILE%\popt_tls\cert.pem` and `key.pem`, locks the key against other users and prints the
fingerprint. Another folder: `-Ordner D:\tls`, show only: `-Zeigen`.
The script uses `openssl` when it is there (for example with "Git for Windows"), otherwise the built-in means of
PowerShell 7. The old Windows PowerShell 5.1 alone is not enough: then `winget install Microsoft.PowerShell` and
start the script with `pwsh`.

### By hand (one command, when openssl is there)

```bash
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 3650 -subj "/CN=PoPT" -keyout key.pem -out cert.pem
chmod 600 key.pem
openssl x509 -in cert.pem -noout -fingerprint -sha256
```

## 2. Enter it in PoPT (station)

**With the GUI:** Settings › **Remote GUI**

- "Allow the remote GUI" on
- Address: `0.0.0.0` (all network cards) or the address of one network card; `127.0.0.1` = this computer only
- Port: free to choose (forward it in the router when the remote GUI comes from outside)
- TLS certificate: full path to `cert.pem`
- TLS key: full path to `key.pem`
- Save

Certificate and key belong together – both or none. Without them the access on an address other than `127.0.0.1`
starts only with the clear text warning (see above).

**Without a GUI (Pi, server):**

```bash
python3 PoPT.py --web gui on --web-host 0.0.0.0 --web-tls "$HOME/popt_tls/cert.pem,$HOME/popt_tls/key.pem"
```

PoPT does not start the listener when the key is readable by other users (Linux/macOS: `chmod 600`).

## 3. Connect (remote GUI)

1. In PoPT on the other computer, the menu "Connect to a remote PoPT …" (or `python3 PoPT.py --remote`):
   computer, port, tick **TLS (encrypted)**, call, password.
2. The first time, "Certificate of the station" appears with the fingerprint in two lines.
3. Compare it with the output of the script on the station. Only when **all** characters are the same: take it.
4. From then on the remote GUI connects without asking.

## System web

The system web (the sysop in the browser) runs on this computer only by default. It is reachable from the network
only with "From the network" (Settings › Web › System web, only at the program): "Home network (private
addresses)" or "Public addresses too".

- **With TLS:** enter certificate and key on the System web tab or use "Use the remote GUI files" - then the same
  pair as above applies. The browser does not know the self-made certificate and warns at the first visit; compare
  the fingerprint it shows with the output of the script before you accept it. With TLS an admin sees host names
  and addresses in plain text.
- **Without TLS:** password and contents cross the network in clear text. PoPT warns in red in the settings and on
  the login page and never shows secrets. With "Public addresses too" every login from a public address is in the
  audit. Better: an SSH tunnel (`ssh -L 10082:127.0.0.1:10082 <station>`) and "From the network" left off.
- **Behind a reverse proxy:** switch on "Behind reverse proxy" and enter the proxy in the security settings among
  the trusted proxies for `web_sys`. The proxy must have TLS and send `X-Forwarded-Proto: https`; else PoPT answers
  403. Only the proxy entered may connect.
- **Allowed host names:** the names you call the station by in the browser (else 400).

## Renewing

The certificate is valid for 3650 days. To renew it, delete `cert.pem` and `key.pem` on the station, run the
script again and restart PoPT or the remote GUI listener. At the next connect every remote GUI shows
"WARNING: the certificate of the station … has changed" with the old and the new fingerprint: compare the new one
with the output of the script and take it only then.

A warning "certificate changed" **without** you having renewed it means: do not connect – someone could be sitting
in between.

## Common errors

| Message | Cause |
|---|---|
| "certificate and key only together" | Only one of the two files entered |
| Listener does not start, the log names the key | `key.pem` is readable by others: `chmod 600 key.pem` |
| "Certificate not confirmed yet." | Fingerprint not taken at the first connect |
| "Certificate changed - not connected." | The station has a new certificate (see Renewing) or someone sits in between |
