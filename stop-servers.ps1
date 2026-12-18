$ErrorActionPreference = 'Stop'
$serverPort = 8765
$serverProcessIds = @(
    Get-NetTCPConnection -LocalPort $serverPort -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
)

if ($serverProcessIds.Count -eq 0) {
    Write-Host 'Chess Analysis server is not running.'
    exit 0
}

foreach ($serverProcessId in $serverProcessIds) {
    $serverProcess = Get-Process -Id $serverProcessId -ErrorAction SilentlyContinue
    if (-not $serverProcess) { continue }

    if ($serverProcess.ProcessName -notin @('python', 'pythonw')) {
        Write-Warning "PID $serverProcessId on port 8765 is not a Python server; it was left running."
        continue
    }

    & "$env:SystemRoot\System32\taskkill.exe" /PID $serverProcessId /T /F | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Chess Analysis server stopped (PID $serverProcessId)."
    }
}
