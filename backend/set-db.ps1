# Adds DATABASE_URL to .env next to this script, keeping the other lines. Input is hidden.
param([string]$EnvFile = (Join-Path $PSScriptRoot ".env"))

function Read-Hidden($prompt) {
    $secure = Read-Host $prompt -AsSecureString
    (New-Object System.Net.NetworkCredential("", $secure)).Password.Trim()
}

$url = Read-Hidden "1) Paste the Session pooler connection string, then press Enter"
# scheme://user[:anything]@host... Whatever is between the user and the LAST "@" is replaced below.
if ($url -notmatch '^(?<start>postgres(?:ql)?://[^:/@]+)(?::.*)?@(?<rest>[^@]+)$') {
    Write-Host "That is not a postgresql://user...@host connection string. .env was not changed."
    exit 1
}
$start = $Matches['start']
$rest = $Matches['rest']

$password = Read-Hidden "2) Paste the database password, then press Enter"
if (-not $password) { Write-Host "No password entered; .env was not changed."; exit 1 }
# Encode characters such as @ # / so they do not break the URL.
$url = "${start}:$([Uri]::EscapeDataString($password))@$rest"

$lines = @()
if (Test-Path $EnvFile) { $lines = @(Get-Content $EnvFile | Where-Object { $_ -notmatch '^\s*DATABASE_URL\s*=' }) }
Set-Content -Path $EnvFile -Value ($lines + "DATABASE_URL=$url") -Encoding ascii
Write-Host "Saved. You can close this tab and tell Claude."
