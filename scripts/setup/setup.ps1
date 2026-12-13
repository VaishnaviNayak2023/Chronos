<#
CHRONOS setup helper (Windows PowerShell).
Installs Tiger CLI (official installer), verifies Node/Python, and prints the
remaining manual steps (browser OAuth cannot be scripted).
#>
$ErrorActionPreference = "Continue"
Write-Host "== CHRONOS environment setup ==" -ForegroundColor Cyan

if (-not (Get-Command tiger -ErrorAction SilentlyContinue)) {
  Write-Host "Installing Tiger CLI via official installer..."
  try { irm https://cli.tigerdata.com/install.ps1 | iex } catch { Write-Host "Tiger install failed: $_" }
}
tiger version

Write-Host "`nNode: $(node --version)  Python: $(python --version)"
Write-Host "`nNext steps (require your browser):"
Write-Host "  tiger auth login"
Write-Host "  tiger service list            # create one if needed: tiger service create --name chronos"
Write-Host "  tiger config set read_only all"
Write-Host "  tiger mcp install"
Write-Host "`nThen set DATABASE_URL + TIGER_SERVICE_ID in .env (copy .env.example) and restart the backend."
