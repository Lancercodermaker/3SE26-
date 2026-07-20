param(
  [ValidateSet('doctor','bootstrap-plan','bootstrap-apply','build','run-scenario','run-suite','collect','restore-guide')]
  [string]$Command,
  [string]$OutputDirectory = '.artifacts\wsl-closed-loop',
  [string]$ApprovedPlanSha256,
  [switch]$ConfirmSystemChanges,
  [ValidateSet('L0','L1','L2','L3')][string]$Level,
  [ValidateSet('contract','pty')][string]$Mode,
  [string]$Scenario,
  [string]$Recording,
  [string]$RecordingManifest,
  [string]$RunDirectory
)

$ErrorActionPreference = 'Stop'
$Distribution = 'Ubuntu-22.04'
$RepositoryMount = '/mnt/e/3SE26-worktrees/wsl-protocol-integration'
$ManifestPath = Join-Path $PSScriptRoot 'bootstrap_manifest.yaml'
$RuntimePath = "$RepositoryMount/tools/wsl/closed_loop.sh"

function Write-Utf8Json {
  param([Parameter(Mandatory = $true)]$Value, [Parameter(Mandatory = $true)][string]$Path)
  $json = $Value | ConvertTo-Json -Depth 16
  $encoding = New-Object System.Text.UTF8Encoding($false)
  [System.IO.File]::WriteAllText($Path, $json + "`n", $encoding)
}

function Write-AtomicUtf8Json {
  param([Parameter(Mandatory = $true)]$Value, [Parameter(Mandatory = $true)][string]$Path)
  $json = $Value | ConvertTo-Json -Depth 16
  $encoding = New-Object System.Text.UTF8Encoding($false)
  $bytes = $encoding.GetBytes($json + "`n")
  $temporaryPath = "$Path.$([Guid]::NewGuid().ToString('N')).tmp"
  $stream = [System.IO.File]::Open(
    $temporaryPath,
    [System.IO.FileMode]::CreateNew,
    [System.IO.FileAccess]::Write,
    [System.IO.FileShare]::None
  )
  try {
    $stream.Write($bytes, 0, $bytes.Length)
    $stream.Flush($true)
  }
  finally {
    $stream.Dispose()
  }
  if ([System.IO.File]::Exists($Path)) {
    $backupPath = "$Path.$([Guid]::NewGuid().ToString('N')).previous"
    [System.IO.File]::Replace($temporaryPath, $Path, $backupPath)
  }
  else {
    [System.IO.File]::Move($temporaryPath, $Path)
  }
}

function New-BootstrapApplyLock {
  param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$PlanSha256
  )
  try {
    $stream = [System.IO.File]::Open(
      $Path,
      [System.IO.FileMode]::CreateNew,
      [System.IO.FileAccess]::Write,
      [System.IO.FileShare]::None
    )
  }
  catch [System.IO.IOException] {
    throw "Refusing to start bootstrap apply because its durable lock already exists: $Path"
  }
  try {
    $encoding = New-Object System.Text.UTF8Encoding($false)
    $bytes = $encoding.GetBytes($PlanSha256 + "`n")
    $stream.Write($bytes, 0, $bytes.Length)
    $stream.Flush($true)
  }
  finally {
    $stream.Dispose()
  }
}

function ConvertTo-StableJson {
  param([Parameter(Mandatory = $true)]$Value)
  return ($Value | ConvertTo-Json -Depth 16)
}

function Read-BootstrapManifest {
  $raw = Get-Content -LiteralPath $ManifestPath -Raw
  $manifest = $raw | ConvertFrom-Json
  if ($manifest.schema_version -ne 1 -or $manifest.distribution -ne $Distribution) {
    throw 'The bootstrap manifest schema or distribution is not supported.'
  }
  if ($manifest.user.name -ne 'sdrdev' -or $manifest.user.home -ne '/home/sdrdev') {
    throw 'The bootstrap manifest may create only user sdrdev with its expected home.'
  }
  if ($manifest.default_user_config.path -ne '/etc/wsl.conf' -or
      $manifest.default_user_config.section -ne 'user' -or
      $manifest.default_user_config.key -ne 'default' -or
      $manifest.default_user_config.value -ne 'sdrdev') {
    throw 'The bootstrap manifest contains a non-allowlisted WSL configuration mutation.'
  }
  if ($manifest.workspace.path -ne '/home/sdrdev/3SE26-' -or $manifest.workspace.source -ne $RepositoryMount) {
    throw 'The bootstrap manifest workspace is outside the allowlisted paths.'
  }
  foreach ($package in $manifest.ros_build_dependencies) {
    if ([string]$package -notmatch '^[a-z0-9][a-z0-9+.-]+$') {
      throw "Invalid package name in bootstrap manifest: $package"
    }
  }
  return $manifest
}

function ConvertTo-WindowsCommandLineArgument {
  param([AllowEmptyString()][string]$Argument)
  if ($Argument.Length -eq 0) { return '""' }
  if ($Argument -notmatch '[\s"]') { return $Argument }
  $quoted = '"'
  $backslashes = 0
  foreach ($character in $Argument.ToCharArray()) {
    if ($character -eq '\') {
      $backslashes++
    }
    elseif ($character -eq '"') {
      $quoted += ('\' * (2 * $backslashes + 1)) + '"'
      $backslashes = 0
    }
    else {
      if ($backslashes -gt 0) { $quoted += '\' * $backslashes; $backslashes = 0 }
      $quoted += $character
    }
  }
  if ($backslashes -gt 0) { $quoted += '\' * (2 * $backslashes) }
  return $quoted + '"'
}

function Invoke-WslCapture {
  param(
    [Parameter(Mandatory = $true)][string[]]$Arguments,
    [System.Text.Encoding]$StandardOutputEncoding = [System.Text.Encoding]::UTF8,
    [System.Text.Encoding]$StandardErrorEncoding = [System.Text.Encoding]::Unicode,
    [AllowEmptyString()][string]$StandardInputText
  )
  $hasStandardInput = $PSBoundParameters.ContainsKey('StandardInputText')
  $wslCommand = Get-Command wsl.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1
  $startInfo = New-Object System.Diagnostics.ProcessStartInfo
  $startInfo.FileName = $wslCommand.Source
  $startInfo.Arguments = (@($Arguments | ForEach-Object { ConvertTo-WindowsCommandLineArgument -Argument $_ }) -join ' ')
  $startInfo.UseShellExecute = $false
  $startInfo.CreateNoWindow = $true
  $startInfo.RedirectStandardOutput = $true
  $startInfo.RedirectStandardError = $true
  $startInfo.RedirectStandardInput = $hasStandardInput
  $startInfo.StandardOutputEncoding = $StandardOutputEncoding
  $startInfo.StandardErrorEncoding = $StandardErrorEncoding
  $process = New-Object System.Diagnostics.Process
  $process.StartInfo = $startInfo
  if (-not $process.Start()) { throw 'Failed to start wsl.exe.' }
  $stdoutTask = $process.StandardOutput.ReadToEndAsync()
  $stderrTask = $process.StandardError.ReadToEndAsync()
  if ($hasStandardInput) {
    $process.StandardInput.Write($StandardInputText)
    $process.StandardInput.Close()
  }
  $process.WaitForExit()
  $stdout = $stdoutTask.Result.Trim()
  $stderr = $stderrTask.Result.Trim()
  $exitCode = $process.ExitCode
  $process.Dispose()
  if ($exitCode -ne 0) {
    throw "wsl.exe failed with exit code ${exitCode}: $($Arguments -join ' ')`n$stderr"
  }
  return [pscustomobject]@{ StandardOutput = $stdout; StandardError = $stderr }
}

function Get-WslVersion {
  $capture = Invoke-WslCapture -Arguments @('--version') -StandardOutputEncoding ([System.Text.Encoding]::Unicode)
  $raw = $capture.StandardOutput
  $match = [regex]::Match($raw, '(?m)^.*?(\d+(?:\.\d+){2,}).*$')
  if ($match.Success) {
    return $match.Groups[1].Value
  }
  return (($raw -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 1).Trim())
}

function Get-DoctorObject {
  param([Parameter(Mandatory = $true)]$Manifest)
  $packageList = @($Manifest.ros_build_dependencies) -join ' '
  $probe = @"
# SDR_WSL_DOCTOR_PROBE_V1
set +e
distribution_version=`$(. /etc/os-release 2>/dev/null; printf '%s' "`${VERSION_ID:-unknown}")
kernel=`$(uname -r 2>/dev/null)
uid=`$(id -u 2>/dev/null)
username=`$(id -un 2>/dev/null)
default_home=''
default_passwd_entry=`$(getent passwd "`$username" 2>/dev/null)
if [ -n "`$default_passwd_entry" ]; then
  default_home=`$(printf '%s\n' "`$default_passwd_entry" | cut -d: -f6)
fi
target_user_exists=0
target_user_uid=''
target_user_passwd_home=''
target_home_present=0
target_home_owner_uid=''
target_home_owner_gid=''
target_passwd_entry=`$(getent passwd sdrdev 2>/dev/null)
if [ -n "`$target_passwd_entry" ]; then
  target_user_exists=1
  target_user_uid=`$(id -u sdrdev 2>/dev/null)
  target_user_passwd_home=`$(printf '%s\n' "`$target_passwd_entry" | cut -d: -f6)
fi
if [ -d '/home/sdrdev' ]; then
  target_home_present=1
  target_home_owner=`$(stat -c %u:%g '/home/sdrdev' 2>/dev/null)
  target_home_owner_uid=`${target_home_owner%%:*}
  target_home_owner_gid=`${target_home_owner#*:}
fi
ros_distro=`${ROS_DISTRO:-}
# SDR_ROS_INSTALLATION_PROBE_V1
if [ -z "`$ros_distro" ] && [ -d /opt/ros ]; then
  ros_distro=`$(
    for candidate in /opt/ros/*; do
      if [ -d "`$candidate" ]; then basename "`$candidate"; fi
    done | LC_ALL=C sort | paste -sd, -
  )
fi
python_version=`$(python3 --version 2>&1)
git_version=`$(git --version 2>&1)
disk_free_bytes=`$(df -Pk / | awk 'NR == 2 { printf "%.0f", `$4 * 1024 }')
proxy_value=`${HTTPS_PROXY:-`${https_proxy:-`${HTTP_PROXY:-`${http_proxy:-}}}}
if printf '%s' "`$proxy_value" | grep -Eiq '(^|://)(localhost|127\.0\.0\.1)(:|/|`$)'; then
  proxy_warning='localhost proxy is configured inside WSL and may not reach the Windows proxy'
else
  proxy_warning=''
fi
workspace_present=0
if [ -d '$($Manifest.workspace.path)' ] &&
   [ "`$(stat -c %U '$($Manifest.workspace.path)' 2>/dev/null)" = '$($Manifest.user.name)' ] &&
   [ -f '$($Manifest.workspace.path)/docs/superpowers/plans/2026-07-18-wsl-local-three-node-closed-loop.md' ] &&
   [ -d '$($Manifest.workspace.path)/sdr_receiver_py_wrapper' ]; then
  workspace_present=1
fi
printf 'distribution_version=%s\n' "`$distribution_version"
printf 'kernel=%s\n' "`$kernel"
printf 'uid=%s\n' "`$uid"
printf 'username=%s\n' "`$username"
printf 'default_home=%s\n' "`$default_home"
printf 'target_user_exists=%s\n' "`$target_user_exists"
printf 'target_user_uid=%s\n' "`$target_user_uid"
printf 'target_user_passwd_home=%s\n' "`$target_user_passwd_home"
printf 'target_home_present=%s\n' "`$target_home_present"
printf 'target_home_owner_uid=%s\n' "`$target_home_owner_uid"
printf 'target_home_owner_gid=%s\n' "`$target_home_owner_gid"
printf 'ros_distro=%s\n' "`$ros_distro"
printf 'python_version=%s\n' "`$python_version"
printf 'git_version=%s\n' "`$git_version"
printf 'disk_free_bytes=%s\n' "`$disk_free_bytes"
printf 'proxy_warning=%s\n' "`$proxy_warning"
printf 'repository_mount=%s\n' '$RepositoryMount'
printf 'workspace_present=%s\n' "`$workspace_present"
for package in $packageList; do
  if dpkg-query -W -f='`${db:Status-Abbrev}' "`$package" 2>/dev/null | grep -q '^ii '; then
    printf 'dependency:%s=1\n' "`$package"
  else
    printf 'dependency:%s=0\n' "`$package"
  fi
done
"@
  $capture = Invoke-WslCapture -Arguments @('-d', $Distribution, '--', 'sh', '-s', 'SDR_WSL_DOCTOR_PROBE_V1') -StandardInputText $probe
  $raw = $capture.StandardOutput
  $fields = @{}
  $dependencyPresence = @{}
  foreach ($line in ($raw -split "`r?`n")) {
    if ($line -match '^dependency:([^=]+)=([01])$') {
      $dependencyPresence[$matches[1]] = ($matches[2] -eq '1')
    }
    elseif ($line -match '^([^=]+)=(.*)$') {
      $fields[$matches[1]] = $matches[2]
    }
  }
  $requiredFields = @(
    'distribution_version','kernel','uid','username','default_home',
    'target_user_exists','target_user_uid','target_user_passwd_home',
    'target_home_present','target_home_owner_uid','target_home_owner_gid',
    'ros_distro','python_version','git_version','disk_free_bytes','proxy_warning','repository_mount'
  )
  foreach ($field in $requiredFields) {
    if (-not $fields.ContainsKey($field)) {
      throw "Doctor probe did not return required field '$field'."
    }
  }
  $dependencies = @()
  foreach ($package in $Manifest.ros_build_dependencies) {
    if (-not $dependencyPresence.ContainsKey([string]$package)) {
      throw "Doctor probe did not return dependency state for '$package'."
    }
    $dependencies += [ordered]@{ name = [string]$package; present = [bool]$dependencyPresence[[string]$package] }
  }
  $workspacePresent = $fields.ContainsKey('workspace_present') -and $fields.workspace_present -eq '1'
  $targetUserExists = $fields.target_user_exists -eq '1'
  $targetUserUid = $null
  $targetHomeOwnerUid = $null
  $targetHomeOwnerGid = $null
  if (-not [string]::IsNullOrWhiteSpace($fields.target_user_uid)) {
    $targetUserUid = [int]$fields.target_user_uid
  }
  if (-not [string]::IsNullOrWhiteSpace($fields.target_home_owner_uid)) {
    $targetHomeOwnerUid = [int]$fields.target_home_owner_uid
  }
  if (-not [string]::IsNullOrWhiteSpace($fields.target_home_owner_gid)) {
    $targetHomeOwnerGid = [int]$fields.target_home_owner_gid
  }
  $proxyWarning = $fields.proxy_warning
  if ([string]::IsNullOrWhiteSpace($proxyWarning)) {
    $proxyWarningLine = $capture.StandardError -split "`r?`n" | Where-Object {
      $_ -match '(?i)localhost'
    } | Select-Object -First 1
    if ($proxyWarningLine) {
      $proxyWarning = ($proxyWarningLine -replace '^\s*wsl:\s*', '').Trim()
    }
  }
  return [ordered]@{
    schema_version = 1
    distribution = [ordered]@{ name = $Distribution; version = $fields.distribution_version }
    wsl = [ordered]@{ version = (Get-WslVersion); kernel = $fields.kernel }
    default_identity = [ordered]@{ uid = [int]$fields.uid; username = $fields.username; home = $fields.default_home }
    target_user = [ordered]@{
      name = [string]$Manifest.user.name
      exists = $targetUserExists
      uid = $targetUserUid
      passwd_home = $(if ($targetUserExists) { $fields.target_user_passwd_home } else { $null })
      home_present = ($fields.target_home_present -eq '1')
      home_owner_uid = $targetHomeOwnerUid
      home_owner_gid = $targetHomeOwnerGid
    }
    ros_distro = $fields.ros_distro
    tools = [ordered]@{ python = $fields.python_version; git = $fields.git_version }
    disk = [ordered]@{ path = '/'; free_bytes = [long]$fields.disk_free_bytes }
    proxy_warning = $proxyWarning
    repository_mount = $fields.repository_mount
    workspace = [ordered]@{ path = [string]$Manifest.workspace.path; present = $workspacePresent }
    dependencies = $dependencies
  }
}

function Write-Doctor {
  param([Parameter(Mandatory = $true)][string]$Directory)
  [System.IO.Directory]::CreateDirectory($Directory) | Out-Null
  $manifest = Read-BootstrapManifest
  $doctor = Get-DoctorObject -Manifest $manifest
  $doctorPath = Join-Path $Directory 'doctor.json'
  Write-Utf8Json -Value $doctor -Path $doctorPath
  return [ordered]@{ Manifest = $manifest; Doctor = $doctor; Path = $doctorPath }
}

function New-BootstrapPlanObject {
  param(
    [Parameter(Mandatory = $true)]$Manifest,
    [Parameter(Mandatory = $true)]$Doctor,
    [Parameter(Mandatory = $true)][string]$DoctorSha256,
    [Parameter(Mandatory = $true)][string]$ManifestSha256
  )
  $mutations = @()
  if ($Doctor.target_user.exists) {
    $targetConflicts = @()
    if ($null -eq $Doctor.target_user.uid -or [int]$Doctor.target_user.uid -eq 0) {
      $targetConflicts += 'UID must exist and must not be 0'
    }
    if ($Doctor.target_user.passwd_home -cne $Manifest.user.home) {
      $targetConflicts += "passwd home must be $($Manifest.user.home)"
    }
    if (-not $Doctor.target_user.home_present) {
      $targetConflicts += "home directory $($Manifest.user.home) must exist"
    }
    if ($null -eq $Doctor.target_user.home_owner_uid -or
        $null -eq $Doctor.target_user.uid -or
        [int]$Doctor.target_user.home_owner_uid -ne [int]$Doctor.target_user.uid) {
      $targetConflicts += 'home owner UID must match the account UID'
    }
    if ($targetConflicts.Count -gt 0) {
      throw "Target user '$($Manifest.user.name)' conflicts with approved account requirements: $($targetConflicts -join '; ')."
    }
  }
  else {
    $mutations += [ordered]@{
      id = 'create-user:sdrdev'
      type = 'create_user'
      user = [string]$Manifest.user.name
      home = [string]$Manifest.user.home
    }
  }
  if ($Doctor.default_identity.username -eq $Manifest.user.name) {
    if (-not $Doctor.target_user.exists -or
        [int]$Doctor.default_identity.uid -ne [int]$Doctor.target_user.uid -or
        $Doctor.default_identity.home -cne $Manifest.user.home) {
      throw "Default identity '$($Manifest.user.name)' conflicts with the independently probed target account."
    }
  }
  else {
    $mutations += [ordered]@{
      id = 'set-default-user:sdrdev'
      type = 'write_wsl_default_user'
      path = [string]$Manifest.default_user_config.path
      section = [string]$Manifest.default_user_config.section
      key = [string]$Manifest.default_user_config.key
      value = [string]$Manifest.default_user_config.value
    }
  }
  $presence = @{}
  foreach ($dependency in $Doctor.dependencies) {
    $presence[[string]$dependency.name] = [bool]$dependency.present
  }
  $missingPackages = @()
  foreach ($package in $Manifest.ros_build_dependencies) {
    if (-not $presence.ContainsKey([string]$package) -or -not $presence[[string]$package]) {
      $missingPackages += [string]$package
    }
  }
  if ($missingPackages.Count -gt 0) {
    $mutations += [ordered]@{
      id = 'install-ros-build-dependencies'
      type = 'install_packages'
      manager = 'apt'
      packages = $missingPackages
    }
  }
  if (-not $Doctor.workspace.present) {
    $mutations += [ordered]@{
      id = 'create-workspace'
      type = 'create_workspace'
      path = [string]$Manifest.workspace.path
      source = [string]$Manifest.workspace.source
      owner = [string]$Manifest.user.name
    }
  }
  return [ordered]@{
    schema_version = 1
    distribution = [string]$Manifest.distribution
    doctor_sha256 = $DoctorSha256
    manifest_sha256 = $ManifestSha256
    repository_mount = $RepositoryMount
    mutations = $mutations
  }
}

function Write-BootstrapPlan {
  param([Parameter(Mandatory = $true)][string]$Directory)
  $doctorResult = Write-Doctor -Directory $Directory
  $doctorSha = (Get-FileHash -LiteralPath $doctorResult.Path -Algorithm SHA256).Hash
  $manifestSha = (Get-FileHash -LiteralPath $ManifestPath -Algorithm SHA256).Hash
  $plan = New-BootstrapPlanObject -Manifest $doctorResult.Manifest -Doctor $doctorResult.Doctor -DoctorSha256 $doctorSha -ManifestSha256 $manifestSha
  $planPath = Join-Path $Directory 'bootstrap-plan.json'
  Write-Utf8Json -Value $plan -Path $planPath
  return $planPath
}

function Invoke-ApprovedMutation {
  param([Parameter(Mandatory = $true)]$Mutation)
  switch ([string]$Mutation.type) {
    'create_user' {
      $script = @"
# mutation:$($Mutation.id)
set -eu
expected_home=/home/sdrdev
validate_sdrdev_user() {
  passwd_entry=`$(getent passwd sdrdev) || return 1
  passwd_uid=`$(printf '%s\n' "`$passwd_entry" | cut -d: -f3)
  passwd_home=`$(printf '%s\n' "`$passwd_entry" | cut -d: -f6)
  actual_uid=`$(id -u sdrdev)
  if [ "`$passwd_uid" != "`$actual_uid" ] || [ "`$actual_uid" -eq 0 ] || [ "`$passwd_home" != "`$expected_home" ] || [ ! -d "`$expected_home" ]; then
    echo "existing sdrdev account conflicts with approved UID/home/directory requirements" >&2
    return 1
  fi
  home_owner_uid=`$(stat -c %u "`$expected_home")
  if [ "`$home_owner_uid" != "`$actual_uid" ]; then
    echo "existing sdrdev home owner UID does not match the account UID" >&2
    return 1
  fi
}
if getent passwd sdrdev >/dev/null 2>&1; then
  validate_sdrdev_user
else
  if [ -e "`$expected_home" ] || [ -L "`$expected_home" ]; then
    echo "refusing to create sdrdev because its approved home path already exists" >&2
    exit 78
  fi
  useradd --create-home --home-dir "`$expected_home" --shell /bin/bash sdrdev
  validate_sdrdev_user
fi
"@
    }
    'write_wsl_default_user' {
      $script = @"
# mutation:$($Mutation.id)
set -eu
target=/etc/wsl.conf
temporary=`$(mktemp /etc/wsl.conf.sdrdev.XXXXXX)
source=/dev/null
if [ -e "`$target" ] || [ -L "`$target" ]; then
  source="`$target"
fi
awk '
BEGIN { in_user=0; saw_user=0; wrote_default=0 }
/^[[:space:]]*\[/ {
  if (in_user && !wrote_default) { print "default=sdrdev"; wrote_default=1 }
  in_user=(`$0 ~ /^[[:space:]]*\[user\][[:space:]]*`$/)
  if (in_user) { saw_user=1 }
}
in_user && /^[[:space:]]*default[[:space:]]*=/ {
  if (!wrote_default) { print "default=sdrdev"; wrote_default=1 }
  next
}
{ print }
END {
  if (in_user && !wrote_default) { print "default=sdrdev"; wrote_default=1 }
  if (!saw_user) { print "[user]"; print "default=sdrdev" }
}' "`$source" 2>/dev/null > "`$temporary"
chmod 0644 "`$temporary"
chown root:root "`$temporary"
mv "`$temporary" "`$target"
"@
    }
    'install_packages' {
      $packages = @($Mutation.packages) -join ' '
      $script = "# mutation:$($Mutation.id)`nset -eu`nDEBIAN_FRONTEND=noninteractive apt-get install -y -- $packages"
    }
    'create_workspace' {
      $script = @"
# mutation:$($Mutation.id)
set -eu
final=/home/sdrdev/3SE26-
test ! -e "`$final" || { echo 'workspace already exists; refusing to overwrite it' >&2; exit 73; }
staging=`$(mktemp -d /home/sdrdev/.3SE26-.staging.XXXXXX)
cp -a /mnt/e/3SE26-worktrees/wsl-protocol-integration/. "`$staging"/
chown -R sdrdev:sdrdev "`$staging"
test "`$(stat -c %U:%G "`$staging")" = sdrdev:sdrdev
test -f "`$staging/docs/superpowers/plans/2026-07-18-wsl-local-three-node-closed-loop.md"
test -d "`$staging/sdr_receiver_py_wrapper"
mv -T --no-clobber "`$staging" "`$final"
test ! -e "`$staging" || { echo 'workspace destination appeared during publish; refusing to overwrite it' >&2; exit 73; }
"@
    }
    default { throw "Unsupported mutation type '$($Mutation.type)'." }
  }
  Invoke-WslCapture -Arguments @('-d', $Distribution, '--user', 'root', '--', 'sh', '-s', "mutation:$($Mutation.id)") -StandardInputText $script | Out-Null
}

function Invoke-BootstrapApply {
  param([Parameter(Mandatory = $true)][string]$Directory)
  if ([string]::IsNullOrWhiteSpace($ApprovedPlanSha256) -or -not $ConfirmSystemChanges.IsPresent) {
    throw 'bootstrap-apply requires both -ApprovedPlanSha256 <exact hash> and -ConfirmSystemChanges.'
  }
  $planPath = Join-Path $Directory 'bootstrap-plan.json'
  $doctorPath = Join-Path $Directory 'doctor.json'
  if (-not (Test-Path -LiteralPath $planPath) -or -not (Test-Path -LiteralPath $doctorPath)) {
    throw 'The approved bootstrap plan and its bound doctor.json must already exist.'
  }
  $actualPlanSha = (Get-FileHash -LiteralPath $planPath -Algorithm SHA256).Hash
  if (-not [string]::Equals($ApprovedPlanSha256, $actualPlanSha, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Approved plan SHA-256 does not match the current plan. Actual: $actualPlanSha"
  }
  $plan = Get-Content -LiteralPath $planPath -Raw | ConvertFrom-Json
  $doctor = Get-Content -LiteralPath $doctorPath -Raw | ConvertFrom-Json
  $actualDoctorSha = (Get-FileHash -LiteralPath $doctorPath -Algorithm SHA256).Hash
  $actualManifestSha = (Get-FileHash -LiteralPath $ManifestPath -Algorithm SHA256).Hash
  if (-not [string]::Equals([string]$plan.doctor_sha256, $actualDoctorSha, [StringComparison]::OrdinalIgnoreCase) -or
      -not [string]::Equals([string]$plan.manifest_sha256, $actualManifestSha, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'The bootstrap plan is stale because its doctor or manifest binding changed.'
  }
  $manifest = Read-BootstrapManifest
  $expected = New-BootstrapPlanObject -Manifest $manifest -Doctor $doctor -DoctorSha256 $actualDoctorSha -ManifestSha256 $actualManifestSha
  if ((ConvertTo-StableJson -Value $plan) -cne (ConvertTo-StableJson -Value $expected)) {
    throw 'The bootstrap plan contains mutations outside the exact manifest-derived ordered plan.'
  }
  $commandLogPath = Join-Path $Directory 'bootstrap-apply-command-log.json'
  if (Test-Path -LiteralPath $commandLogPath) {
    throw "Refusing to overwrite an existing bootstrap apply command log: $commandLogPath"
  }
  $lockPath = Join-Path $Directory 'bootstrap-apply.lock'
  New-BootstrapApplyLock -Path $lockPath -PlanSha256 $actualPlanSha
  $liveDoctor = Get-DoctorObject -Manifest $manifest
  $liveExpected = New-BootstrapPlanObject -Manifest $manifest -Doctor $liveDoctor -DoctorSha256 $actualDoctorSha -ManifestSha256 $actualManifestSha
  $approvedMutationJson = ConvertTo-Json -InputObject @($plan.mutations) -Depth 16 -Compress
  $liveMutationJson = ConvertTo-Json -InputObject @($liveExpected.mutations) -Depth 16 -Compress
  $criticalFactsChanged =
    $liveDoctor.distribution.name -cne $doctor.distribution.name -or
    $liveDoctor.distribution.version -cne $doctor.distribution.version -or
    (ConvertTo-StableJson -Value $liveDoctor.default_identity) -cne (ConvertTo-StableJson -Value $doctor.default_identity) -or
    (ConvertTo-StableJson -Value $liveDoctor.target_user) -cne (ConvertTo-StableJson -Value $doctor.target_user) -or
    $liveDoctor.repository_mount -cne $doctor.repository_mount
  if ($criticalFactsChanged -or $approvedMutationJson -cne $liveMutationJson) {
    throw 'The approved bootstrap plan is stale because live WSL planning facts or ordered mutation intent changed.'
  }
  $applyLog = [ordered]@{
    schema_version = 1
    approved_plan_sha256 = $actualPlanSha
    entries = @()
  }
  Write-AtomicUtf8Json -Value $applyLog -Path $commandLogPath
  foreach ($mutation in $plan.mutations) {
    $entry = [ordered]@{
      mutation_id = [string]$mutation.id
      mutation_type = [string]$mutation.type
      status = 'started'
      error = $null
    }
    $applyLog.entries += $entry
    Write-AtomicUtf8Json -Value $applyLog -Path $commandLogPath
    try {
      Invoke-ApprovedMutation -Mutation $mutation
      $entry.status = 'succeeded'
    }
    catch {
      $entry.status = 'failed'
      $entry.error = $_.Exception.Message
      Write-AtomicUtf8Json -Value $applyLog -Path $commandLogPath
      throw
    }
    Write-AtomicUtf8Json -Value $applyLog -Path $commandLogPath
  }
}

function Invoke-RuntimeCommand {
  $arguments = @('-d', $Distribution, '--', 'bash', $RuntimePath, $Command)
  foreach ($value in @($Level, $Mode, $Scenario, $Recording, $RecordingManifest, $RunDirectory, $OutputDirectory)) {
    if (-not [string]::IsNullOrWhiteSpace([string]$value)) {
      $arguments += [string]$value
    }
  }
  & wsl.exe @arguments
  exit $LASTEXITCODE
}

try {
  switch ($Command) {
    'doctor' {
      $result = Write-Doctor -Directory $OutputDirectory
      Write-Output $result.Path
    }
    'bootstrap-plan' {
      Write-Output (Write-BootstrapPlan -Directory $OutputDirectory)
    }
    'bootstrap-apply' {
      Invoke-BootstrapApply -Directory $OutputDirectory
    }
    'restore-guide' {
      Write-Output 'Restore is a manual operator action. Automation never unregisters or overwrites a distribution.'
      Write-Output 'wsl.exe --shutdown'
      Write-Output 'wsl.exe --import Ubuntu-22.04-Restored "<install-directory>" "<snapshot.tar>" --version 2'
      Write-Output 'wsl.exe --distribution Ubuntu-22.04-Restored'
    }
    { $_ -in @('build','run-scenario','run-suite','collect') } {
      Invoke-RuntimeCommand
    }
    default { throw "Command is required and must be an explicitly supported verb." }
  }
}
catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
