# ============================================================
# Database Backup (Windows)
# ============================================================

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $ROOT

$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupDir = "backups"
$maxBackups = 10

New-Item -ItemType Directory -Path $backupDir -Force | Out-Null

Write-Host "Creando backup de base de datos..." -ForegroundColor Yellow

$backupFile = "$backupDir\vigilance_$timestamp.sql"
& services\pgsql\bin\pg_dump.exe -U vigilance -h localhost vigilance > $backupFile

$size = [math]::Round((Get-Item $backupFile).Length / 1MB, 2)
Write-Host "Backup creado: $backupFile ($size MB)" -ForegroundColor Green

# Rotate old backups
$backups = Get-ChildItem "$backupDir\vigilance_*.sql" | Sort-Object LastWriteTime -Descending
if ($backups.Count -gt $maxBackups) {
    $toDelete = $backups | Select-Object -Skip $maxBackups
    foreach ($old in $toDelete) {
        Remove-Item $old.FullName
        Write-Host "  Backup antiguo eliminado: $($old.Name)" -ForegroundColor Yellow
    }
}

Write-Host ""
