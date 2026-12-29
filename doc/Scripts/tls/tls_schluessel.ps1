# PoPT: eigenes TLS-Zertifikat und Schlüssel für Fern-GUI, System-Web, BBS-Web und Mailserver erzeugen.
# Windows. Nimmt openssl, wenn es da ist (z.B. aus "Git for Windows"), sonst PowerShell 7 (ohne Zusatz).
# Windows PowerShell 5.1 allein reicht nicht: dann PowerShell 7 installieren (winget install Microsoft.PowerShell)
# oder Git for Windows.
#
#   pwsh -File tls_schluessel.ps1                 -> legt %USERPROFILE%\popt_tls\cert.pem und key.pem an
#   pwsh -File tls_schluessel.ps1 -Ordner D:\tls  -> legt sie in diesem Ordner an
#   pwsh -File tls_schluessel.ps1 -Zeigen         -> zeigt nur den Fingerabdruck eines vorhandenen Zertifikats
#
# Ein vorhandenes Paar wird nie überschrieben. Zum Erneuern die beiden Dateien vorher selbst löschen;
# danach muss jede Fern-GUI den neuen Fingerabdruck einmal bestätigen.
param(
    [string]$Ordner = (Join-Path $env:USERPROFILE 'popt_tls'),
    [switch]$Zeigen
)
$ErrorActionPreference = 'Stop'
$Cert = Join-Path $Ordner 'cert.pem'
$Key  = Join-Path $Ordner 'key.pem'
$Tage = 3650

function Fingerabdruck([string]$pfad) {
    # SHA-256 der DER-Form in zwei Zeilen zu 16 Paaren, genau so wie die Fern-GUI ihn anzeigt
    $text = Get-Content -Raw $pfad
    $b64 = ($text -replace '-----[^-]+-----', '') -replace '\s', ''
    $der = [Convert]::FromBase64String($b64)
    $sha = [System.Security.Cryptography.SHA256]::Create().ComputeHash($der)
    $paare = $sha | ForEach-Object { $_.ToString('X2') }
    ($paare[0..15] -join ':')
    ($paare[16..31] -join ':')
}

if ($Zeigen) {
    if (-not (Test-Path $Cert)) { Write-Error "Kein Zertifikat: $Cert" }
    "Fingerabdruck (SHA-256) von ${Cert}:"
    Fingerabdruck $Cert
    exit 0
}

if ((Test-Path $Cert) -or (Test-Path $Key)) {
    Write-Host "Es gibt schon $Cert oder $Key - nichts geändert."
    Write-Host "Fingerabdruck anzeigen: pwsh -File $PSCommandPath -Ordner `"$Ordner`" -Zeigen"
    exit 1
}

New-Item -ItemType Directory -Force -Path $Ordner | Out-Null
$Name = "PoPT $env:COMPUTERNAME"

$openssl = Get-Command openssl -ErrorAction SilentlyContinue
if (-not $openssl) {
    $git = 'C:\Program Files\Git\usr\bin\openssl.exe'
    if (Test-Path $git) { $openssl = Get-Item $git }
}

if ($openssl) {
    & $openssl.Source req -x509 -newkey rsa:3072 -sha256 -nodes -days $Tage `
        -subj "/CN=$Name" -keyout $Key -out $Cert 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Error 'openssl ist fehlgeschlagen.' }
}
elseif ($PSVersionTable.PSVersion.Major -ge 7) {
    $rsa = [System.Security.Cryptography.RSA]::Create(3072)
    $req = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
        "CN=$Name", $rsa, [System.Security.Cryptography.HashAlgorithmName]::SHA256,
        [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $x = $req.CreateSelfSigned([DateTimeOffset]::Now.AddDays(-1), [DateTimeOffset]::Now.AddDays($Tage))
    $nl = "`n"
    $certPem = '-----BEGIN CERTIFICATE-----' + $nl +
        [Convert]::ToBase64String($x.RawData, 'InsertLineBreaks') + $nl + '-----END CERTIFICATE-----' + $nl
    $keyPem = '-----BEGIN PRIVATE KEY-----' + $nl +
        [Convert]::ToBase64String($rsa.ExportPkcs8PrivateKey(), 'InsertLineBreaks') + $nl +
        '-----END PRIVATE KEY-----' + $nl
    [IO.File]::WriteAllText($Cert, $certPem)
    [IO.File]::WriteAllText($Key, $keyPem)
}
else {
    Write-Error ('Weder openssl noch PowerShell 7 gefunden. Bitte PowerShell 7 installieren ' +
        '(winget install Microsoft.PowerShell) und das Skript mit pwsh starten.')
}

# Schlüssel nur für den eigenen Benutzer: Vererbung aus, nur du hast Zugriff
icacls $Key /inheritance:r /grant:r "${env:USERNAME}:F" | Out-Null

"Fertig."
"  Zertifikat: $Cert"
"  Schlüssel:  $Key   (nur für dich lesbar, nie weitergeben)"
"  Gültig:     $Tage Tage"
""
"Fingerabdruck (SHA-256) - aufschreiben, die Fern-GUI fragt beim ersten Verbinden danach:"
Fingerabdruck $Cert
