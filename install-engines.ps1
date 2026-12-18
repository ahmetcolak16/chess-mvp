$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$enginesRoot = Join-Path $projectRoot 'engines'
$nativeRoot = Join-Path $enginesRoot 'stockfish-19'
$liteRoot = Join-Path $enginesRoot 'stockfish-19-lite'
$downloadRoot = Join-Path $enginesRoot '.downloads'
$nativeExe = Join-Path $nativeRoot 'stockfish.exe'
$liteScript = Join-Path $liteRoot 'stockfish-19-lite-single.js'
$liteWasm = Join-Path $liteRoot 'stockfish-19-lite-single.wasm'
$stockfishLicense = Join-Path $enginesRoot 'LICENSE-Stockfish.txt'
$liteLicense = Join-Path $enginesRoot 'LICENSE-Stockfish-js.txt'

# Verified official SHA-256 checksums (Stockfish sf_19 & Stockfish.js v19.0.0)
$EXPECTED = @{
    NativeZip        = @{
        Url    = 'https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip'
        Bytes  = 81431614
        Sha256 = '3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7'
    }
    NativeExe        = @{
        Bytes  = 103046300
        Sha256 = '45bc8e4969147db9c2eb533810637994619bff0eacc81ccfd9854394901bcbd0'
    }
    LiteScript       = @{
        Url    = 'https://github.com/nmrugg/stockfish.js/releases/download/v19.0.0/stockfish-19-lite-single.js'
        Bytes  = 21415
        Sha256 = 'd3344124ab067fb0b90ee77873bb8e9fbf5fc01bc525fe714b0f942581e889e6'
    }
    LiteWasm         = @{
        Url    = 'https://github.com/nmrugg/stockfish.js/releases/download/v19.0.0/stockfish-19-lite-single.wasm'
        Bytes  = 1787571
        Sha256 = '57ac2d72312aba346760e3f173f687a8c211208e97a87268436f7f0e10bb5387'
    }
    StockfishLicense = @{
        Url    = 'https://raw.githubusercontent.com/official-stockfish/Stockfish/sf_19/Copying.txt'
        Bytes  = 35149
        Sha256 = '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986'
    }
    LiteLicense      = @{
        Url    = 'https://raw.githubusercontent.com/nmrugg/stockfish.js/v19.0.0/Copying.txt'
        Bytes  = 35821
        Sha256 = '0b383d5a63da644f628d99c33976ea6487ed89aaa59f0b3257992deac1171e6b'
    }
}

New-Item -ItemType Directory -Force -Path $nativeRoot, $liteRoot, $downloadRoot | Out-Null

function Test-FileIntegrity {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [long]$ExpectedBytes = 0
    )
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    if ($ExpectedBytes -gt 0 -and (Get-Item -LiteralPath $Path).Length -ne $ExpectedBytes) {
        return $false
    }
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    return ($actual -eq $ExpectedSha256.ToLowerInvariant())
}

function Assert-FileIntegrity {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [long]$ExpectedBytes = 0,
        [string]$Label = $Path
    )
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Integrity check failed: file not found ($Label)."
    }
    $actualBytes = (Get-Item -LiteralPath $Path).Length
    if ($ExpectedBytes -gt 0 -and $actualBytes -ne $ExpectedBytes) {
        throw "Integrity check failed for $Label`: expected $ExpectedBytes bytes, got $actualBytes bytes."
    }
    $actualSha256 = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    $expectedLower = $ExpectedSha256.ToLowerInvariant()
    if ($actualSha256 -ne $expectedLower) {
        throw "SHA-256 verification failed for $Label!`n  Expected: $expectedLower`n  Actual:   $actualSha256`nInstallation aborted safely."
    }
}

function Get-VerifiedAsset {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Target,
        [Parameter(Mandatory = $true)][string]$ExpectedSha256,
        [long]$ExpectedBytes = 0,
        [string]$Label = $Url
    )
    Invoke-WebRequest -Uri $Url -OutFile $Target -UseBasicParsing
    Assert-FileIntegrity -Path $Target -ExpectedSha256 $ExpectedSha256 -ExpectedBytes $ExpectedBytes -Label $Label
}

try {
    if (Test-FileIntegrity -Path $nativeExe -ExpectedSha256 $EXPECTED.NativeExe.Sha256 -ExpectedBytes $EXPECTED.NativeExe.Bytes) {
        Write-Host 'Verified existing Stockfish 19 (stockfish.exe); skipping download.'
    }
    else {
        $archive = Join-Path $downloadRoot 'stockfish-windows-x86-64-universal.zip'
        $extractRoot = Join-Path $downloadRoot 'stockfish-19-extracted'
        Write-Host 'Downloading Stockfish 19 (sf_19)...'
        Get-VerifiedAsset -Url $EXPECTED.NativeZip.Url -Target $archive -ExpectedSha256 $EXPECTED.NativeZip.Sha256 -ExpectedBytes $EXPECTED.NativeZip.Bytes -Label 'stockfish-windows-x86-64-universal.zip'
        Expand-Archive -LiteralPath $archive -DestinationPath $extractRoot -Force
        $engineFile = Get-ChildItem -LiteralPath $extractRoot -Filter '*.exe' -File -Recurse |
            Select-Object -First 1
        if (-not $engineFile) { throw 'The Stockfish 19 archive did not contain a Windows executable.' }
        Assert-FileIntegrity -Path $engineFile.FullName -ExpectedSha256 $EXPECTED.NativeExe.Sha256 -ExpectedBytes $EXPECTED.NativeExe.Bytes -Label 'stockfish.exe'
        $stagedNativeExe = Join-Path $downloadRoot 'stockfish.exe'
        Copy-Item -LiteralPath $engineFile.FullName -Destination $stagedNativeExe -Force
        Move-Item -LiteralPath $stagedNativeExe -Destination $nativeExe -Force
        Write-Host 'Installed and verified Stockfish 19 (stockfish.exe).'
    }

    if (Test-FileIntegrity -Path $liteScript -ExpectedSha256 $EXPECTED.LiteScript.Sha256 -ExpectedBytes $EXPECTED.LiteScript.Bytes) {
        Write-Host 'Verified existing Stockfish 19 Lite script; skipping download.'
    }
    else {
        $stagedScript = Join-Path $downloadRoot 'stockfish-19-lite-single.js'
        Get-VerifiedAsset -Url $EXPECTED.LiteScript.Url -Target $stagedScript -ExpectedSha256 $EXPECTED.LiteScript.Sha256 -ExpectedBytes $EXPECTED.LiteScript.Bytes -Label 'stockfish-19-lite-single.js'
        Move-Item -LiteralPath $stagedScript -Destination $liteScript -Force
        Write-Host 'Installed and verified Stockfish 19 Lite script.'
    }

    if (Test-FileIntegrity -Path $liteWasm -ExpectedSha256 $EXPECTED.LiteWasm.Sha256 -ExpectedBytes $EXPECTED.LiteWasm.Bytes) {
        Write-Host 'Verified existing Stockfish 19 Lite WASM; skipping download.'
    }
    else {
        $stagedWasm = Join-Path $downloadRoot 'stockfish-19-lite-single.wasm'
        Get-VerifiedAsset -Url $EXPECTED.LiteWasm.Url -Target $stagedWasm -ExpectedSha256 $EXPECTED.LiteWasm.Sha256 -ExpectedBytes $EXPECTED.LiteWasm.Bytes -Label 'stockfish-19-lite-single.wasm'
        Move-Item -LiteralPath $stagedWasm -Destination $liteWasm -Force
        Write-Host 'Installed and verified Stockfish 19 Lite WASM.'
    }

    if (-not (Test-FileIntegrity -Path $stockfishLicense -ExpectedSha256 $EXPECTED.StockfishLicense.Sha256 -ExpectedBytes $EXPECTED.StockfishLicense.Bytes)) {
        $stagedLicense = Join-Path $downloadRoot 'LICENSE-Stockfish.txt'
        Get-VerifiedAsset -Url $EXPECTED.StockfishLicense.Url -Target $stagedLicense -ExpectedSha256 $EXPECTED.StockfishLicense.Sha256 -ExpectedBytes $EXPECTED.StockfishLicense.Bytes -Label 'LICENSE-Stockfish.txt'
        Move-Item -LiteralPath $stagedLicense -Destination $stockfishLicense -Force
    }

    if (-not (Test-FileIntegrity -Path $liteLicense -ExpectedSha256 $EXPECTED.LiteLicense.Sha256 -ExpectedBytes $EXPECTED.LiteLicense.Bytes)) {
        $stagedLicense = Join-Path $downloadRoot 'LICENSE-Stockfish-js.txt'
        Get-VerifiedAsset -Url $EXPECTED.LiteLicense.Url -Target $stagedLicense -ExpectedSha256 $EXPECTED.LiteLicense.Sha256 -ExpectedBytes $EXPECTED.LiteLicense.Bytes -Label 'LICENSE-Stockfish-js.txt'
        Move-Item -LiteralPath $stagedLicense -Destination $liteLicense -Force
    }

    Write-Host 'Stockfish 19 and Stockfish 19 Lite are installed and SHA-256 verified in the project engines folder.'
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
        Write-Warning 'Node.js was not found. Stockfish 19 Lite is installed but cannot run until Node.js is installed.'
    }
}
finally {
    if (Test-Path -LiteralPath $downloadRoot -PathType Container) {
        $resolvedDownloadRoot = (Resolve-Path -LiteralPath $downloadRoot).Path
        $resolvedEnginesRoot = (Resolve-Path -LiteralPath $enginesRoot).Path
        $enginesPrefix = $resolvedEnginesRoot.TrimEnd([char[]]@('\', '/')) + [System.IO.Path]::DirectorySeparatorChar
        if ($resolvedDownloadRoot.StartsWith($enginesPrefix, [StringComparison]::OrdinalIgnoreCase)) {
            Remove-Item -LiteralPath $resolvedDownloadRoot -Recurse -Force
        }
    }
}
