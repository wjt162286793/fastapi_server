$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$installDir = Join-Path $projectRoot "tools\tusd"
$tusdExe = Join-Path $installDir "tusd.exe"
$version = "2.10.4"
$expectedSha256 = "67ae9c8b308c2836c7b3d972130b7524af0a8e2b6153b81297a8837bf30fca92"

function Get-EnvValue([string]$name, [string]$defaultValue) {
    $processValue = [Environment]::GetEnvironmentVariable($name)
    if ($processValue) {
        return $processValue
    }

    $envFile = Join-Path $projectRoot ".env"
    if (Test-Path $envFile) {
        foreach ($line in Get-Content $envFile) {
            if ($line -match "^\s*$name\s*=\s*(.*?)\s*$") {
                return $Matches[1].Trim('"').Trim("'")
            }
        }
    }
    return $defaultValue
}

New-Item -ItemType Directory -Force -Path $installDir | Out-Null
if (-not (Test-Path $tusdExe)) {
    $archive = Join-Path $env:TEMP "tusd_windows_amd64_v$version.zip"
    $url = "https://github.com/tus/tusd/releases/download/v$version/tusd_windows_amd64.zip"
    Write-Host "Downloading official tusd v$version..."
    Invoke-WebRequest -Uri $url -OutFile $archive
    $actualSha256 = (Get-FileHash -Path $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualSha256 -ne $expectedSha256) {
        Remove-Item $archive -Force
        throw "tusd archive checksum mismatch"
    }

    $extractDir = Join-Path $env:TEMP "tusd_windows_amd64_v$version"
    Remove-Item $extractDir -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive -Path $archive -DestinationPath $extractDir -Force
    $binary = Get-ChildItem $extractDir -Filter "tusd.exe" -Recurse | Select-Object -First 1
    if (-not $binary) {
        throw "tusd.exe was not found in the official archive"
    }
    Copy-Item $binary.FullName $tusdExe -Force
    Remove-Item $archive, $extractDir -Recurse -Force
}

$uploadDir = Get-EnvValue "TUSD_UPLOAD_DIR" (Get-EnvValue "UPLOAD_DIR" "public/uploadFile")
if (-not [System.IO.Path]::IsPathRooted($uploadDir)) {
    $uploadDir = Join-Path $projectRoot $uploadDir
}
New-Item -ItemType Directory -Force -Path $uploadDir | Out-Null

$maxSizeMb = [int](Get-EnvValue "UPLOAD_MAX_SIZE_MB" "1024")
$maxSizeBytes = $maxSizeMb * 1024 * 1024
$hostName = Get-EnvValue "TUSD_HOST" "127.0.0.1"
$port = Get-EnvValue "TUSD_PORT" "8052"
$basePath = Get-EnvValue "TUSD_BASE_PATH" "/fileMode/"
$apiPort = Get-EnvValue "PORT" "8051"
$hookUrl = Get-EnvValue "TUSD_HOOK_URL" "http://127.0.0.1:$apiPort/fileMode/internal/pre-create"

$arguments = @(
    "-host", $hostName,
    "-port", $port,
    "-base-path", $basePath,
    "-upload-dir", $uploadDir,
    "-max-size", "$maxSizeBytes",
    "-hooks-http", $hookUrl,
    "-hooks-http-forward-headers", "Authorization",
    "-cors-allow-headers", "Authorization",
    "-disable-download",
    "-disable-termination"
)
if ((Get-EnvValue "TUSD_BEHIND_PROXY" "false").ToLowerInvariant() -eq "true") {
    $arguments += "-behind-proxy"
}

Write-Host "Starting tusd at http://${hostName}:$port$basePath"
Write-Host "Upload directory: $uploadDir"
& $tusdExe @arguments
exit $LASTEXITCODE
