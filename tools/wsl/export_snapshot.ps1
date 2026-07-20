param(
  [string]$Distribution = 'Ubuntu-22.04',
  [Parameter(Mandatory = $true)][string]$DestinationDirectory,
  [long]$MinimumFreeBytes = 1GB
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Distribution)) {
  throw 'Distribution must not be empty.'
}

[System.IO.Directory]::CreateDirectory($DestinationDirectory) | Out-Null
$resolvedDestination = (Resolve-Path -LiteralPath $DestinationDirectory).Path
$destinationRoot = [System.IO.Path]::GetPathRoot($resolvedDestination)
$drive = New-Object System.IO.DriveInfo($destinationRoot)
if ($drive.AvailableFreeSpace -lt $MinimumFreeBytes) {
  throw "Snapshot destination has $($drive.AvailableFreeSpace) free bytes; at least $MinimumFreeBytes are required."
}

$timestamp = [DateTimeOffset]::Now.ToString('yyyyMMddTHHmmssfffzzz').Replace(':', '')
$safeDistribution = $Distribution -replace '[^A-Za-z0-9._-]', '_'
$snapshotFileName = "$safeDistribution-$timestamp.tar"
$snapshotPath = Join-Path $resolvedDestination $snapshotFileName
$manifestPath = "$snapshotPath.json"
$operationId = [Guid]::NewGuid().ToString('N')
$stagingPath = Join-Path $resolvedDestination ".$snapshotFileName.$operationId.staging"

& wsl.exe --shutdown
if ($LASTEXITCODE -ne 0) {
  throw "wsl.exe --shutdown failed with exit code $LASTEXITCODE."
}

& wsl.exe --export $Distribution $stagingPath
if ($LASTEXITCODE -ne 0) {
  throw "wsl.exe --export failed with exit code $LASTEXITCODE; any partial artifact was preserved at $stagingPath."
}

$stagingSnapshot = Get-Item -LiteralPath $stagingPath
if ($stagingSnapshot.Length -le 0) {
  throw "WSL export produced an empty snapshot at $stagingPath."
}

$sha256 = (Get-FileHash -LiteralPath $stagingPath -Algorithm SHA256).Hash
[System.IO.File]::Move($stagingPath, $snapshotPath)
$snapshot = Get-Item -LiteralPath $snapshotPath
$manifest = [ordered]@{
  schema_version = 1
  distribution = $Distribution
  path = $snapshot.FullName
  size_bytes = [long]$snapshot.Length
  sha256 = $sha256
  created_at_utc = [DateTimeOffset]::UtcNow.ToString('o')
}
$manifestJson = $manifest | ConvertTo-Json -Depth 8
$encoding = New-Object System.Text.UTF8Encoding($false)
$manifestBytes = $encoding.GetBytes($manifestJson + "`n")
$manifestStagingPath = Join-Path $resolvedDestination ".$snapshotFileName.$operationId.manifest-staging"
try {
  $manifestStream = [System.IO.File]::Open(
    $manifestStagingPath,
    [System.IO.FileMode]::CreateNew,
    [System.IO.FileAccess]::Write,
    [System.IO.FileShare]::None
  )
  try {
    $manifestStream.Write($manifestBytes, 0, $manifestBytes.Length)
    $manifestStream.Flush($true)
  }
  finally {
    $manifestStream.Dispose()
  }
  [System.IO.File]::Move($manifestStagingPath, $manifestPath)
}
catch {
  $manifestFailure = $_.Exception.Message
  $unmanifestedPath = "$snapshotPath.unmanifested.$([Guid]::NewGuid().ToString('N'))"
  try {
    [System.IO.File]::Move($snapshotPath, $unmanifestedPath)
  }
  catch {
    throw "Snapshot manifest failed: $manifestFailure. Quarantine rename also failed: $($_.Exception.Message). Snapshot evidence remains at $snapshotPath; manifest staging evidence, if created, remains at $manifestStagingPath."
  }
  throw "Snapshot manifest failed: $manifestFailure. The new snapshot was quarantined at $unmanifestedPath; manifest staging evidence, if created, remains at $manifestStagingPath."
}

Write-Output $snapshot.FullName
Write-Output $manifestPath
