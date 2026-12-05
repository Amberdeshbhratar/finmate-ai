# Saves your Groq key to .env next to this script. Input is hidden.
$secure = Read-Host "Paste your NEW Groq key, then press Enter" -AsSecureString
$key = (New-Object System.Net.NetworkCredential("", $secure)).Password.Trim()
if (-not $key) { Write-Host "Nothing entered; .env was not changed."; exit 1 }
Set-Content -Path (Join-Path $PSScriptRoot ".env") -Value "GROQ_API_KEY=$key" -Encoding ascii
Write-Host "Saved. You can close this tab and tell Claude."
