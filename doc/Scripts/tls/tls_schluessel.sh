#!/bin/sh
# PoPT: eigenes TLS-Zertifikat und Schlüssel für Fern-GUI, System-Web, BBS-Web und Mailserver erzeugen.
# Linux und macOS. Braucht nur openssl (Linux: Paket openssl, macOS: schon dabei).
#
#   sh tls_schluessel.sh               -> legt ~/popt_tls/cert.pem und ~/popt_tls/key.pem an
#   sh tls_schluessel.sh /pfad/ordner  -> legt sie in diesem Ordner an
#   sh tls_schluessel.sh --zeigen [ordner]  -> zeigt nur den Fingerabdruck eines vorhandenen Zertifikats
#
# Ein vorhandenes Paar wird nie überschrieben. Zum Erneuern die beiden Dateien vorher selbst löschen;
# danach muss jede Fern-GUI den neuen Fingerabdruck einmal bestätigen.
set -eu

ZEIGEN=0
if [ "${1:-}" = "--zeigen" ]; then ZEIGEN=1; shift; fi
DIR="${1:-$HOME/popt_tls}"
CERT="$DIR/cert.pem"
KEY="$DIR/key.pem"
TAGE=3650

if ! command -v openssl >/dev/null 2>&1; then
    echo "openssl fehlt. Linux: z.B. 'sudo apt install openssl'. macOS: ist normalerweise dabei." >&2
    exit 1
fi

fingerabdruck() {
    # SHA-256 des Zertifikats in zwei Zeilen zu 16 Paaren, genau so wie die Fern-GUI ihn anzeigt
    openssl x509 -in "$CERT" -noout -fingerprint -sha256 | sed 's/^.*=//' | tr 'a-f' 'A-F' \
        | awk '{print substr($0, 1, 47); print substr($0, 49)}'
}

if [ "$ZEIGEN" = 1 ]; then
    [ -f "$CERT" ] || { echo "Kein Zertifikat: $CERT" >&2; exit 1; }
    echo "Fingerabdruck (SHA-256) von $CERT:"
    fingerabdruck
    exit 0
fi

if [ -e "$CERT" ] || [ -e "$KEY" ]; then
    echo "Es gibt schon $CERT oder $KEY - nichts geändert." >&2
    echo "Fingerabdruck anzeigen: sh $0 --zeigen \"$DIR\"" >&2
    exit 1
fi

mkdir -p "$DIR"
chmod 700 "$DIR"
umask 077
NAME="PoPT $(hostname 2>/dev/null || echo station)"
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days "$TAGE" \
    -subj "/CN=$NAME" -keyout "$KEY" -out "$CERT" >/dev/null 2>&1
chmod 600 "$KEY"
chmod 644 "$CERT"

echo "Fertig."
echo "  Zertifikat: $CERT"
echo "  Schlüssel:  $KEY   (nur für dich lesbar, nie weitergeben)"
echo "  Gültig:     $TAGE Tage"
echo
echo "Fingerabdruck (SHA-256) - aufschreiben, die Fern-GUI fragt beim ersten Verbinden danach:"
fingerabdruck
