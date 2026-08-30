param(
  [switch]$RequireAuthenticode,
  [string]$EvidenceDir = "",
  [Parameter(Mandatory=$true)][string]$PythonExe
)
$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = (Resolve-Path (Join-Path $ScriptDir '..\..')).Path
$Tauri = Join-Path $Root 'native-tauri'
$RustCore = Join-Path $Root 'native-rust'
$IsWindowsHost = ($env:OS -eq 'Windows_NT')
if (-not $IsWindowsHost) { throw 'Borion candidate build is Windows-only.' }
$PythonExe=[System.IO.Path]::GetFullPath($PythonExe)
if(-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)){ throw 'Explicit candidate Python interpreter does not exist.' }
$pythonExeSha256Before=(Get-FileHash -Algorithm SHA256 -LiteralPath $PythonExe).Hash.ToLowerInvariant()
$pythonVersionOutput=(& $PythonExe --version 2>&1 | Out-String).Trim()
if($LASTEXITCODE -ne 0 -or $pythonVersionOutput -notmatch 'Python\s+(\d+)\.(\d+)\.(\d+)'){ throw 'Explicit candidate Python interpreter version capture failed.' }
if([int]$Matches[1] -lt 3 -or ([int]$Matches[1] -eq 3 -and [int]$Matches[2] -lt 11)){ throw 'Borion candidate build requires Python 3.11 or newer.' }
function Assert-PythonIdentity([string]$Phase){
  if(-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)){ throw "Candidate Python interpreter disappeared during $Phase." }
  $now=(Get-FileHash -Algorithm SHA256 -LiteralPath $PythonExe).Hash.ToLowerInvariant()
  if($now -ne $pythonExeSha256Before){ throw "Candidate Python interpreter changed during $Phase." }
}
Assert-PythonIdentity 'initialization'
$forbiddenCargoEnvironment=@('RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS','RUSTC_WRAPPER','RUSTC_WORKSPACE_WRAPPER','CARGO_BUILD_RUSTC_WRAPPER','CARGO_BUILD_TARGET','RUSTDOCFLAGS','RUSTUP_TOOLCHAIN')
$environmentOverrideBlockers=@()
foreach($name in $forbiddenCargoEnvironment){
  $item=Get-Item -LiteralPath ('Env:'+$name) -ErrorAction SilentlyContinue
  if($item -and -not [string]::IsNullOrWhiteSpace([string]$item.Value)){ $environmentOverrideBlockers += $name }
}
foreach($item in Get-ChildItem Env:){
  if($item.Name.StartsWith('CARGO_PROFILE_',[System.StringComparison]::OrdinalIgnoreCase)){ $environmentOverrideBlockers += $item.Name }
  if($item.Name.StartsWith('CARGO_TARGET_',[System.StringComparison]::OrdinalIgnoreCase) -and $item.Name -ne 'CARGO_TARGET_DIR'){ $environmentOverrideBlockers += $item.Name }
}
$environmentOverrideBlockers=@($environmentOverrideBlockers | Sort-Object -Unique)
if($environmentOverrideBlockers.Count -gt 0){ throw ('Forbidden Cargo/Rust environment override(s): '+($environmentOverrideBlockers -join ', ')) }
$ReleaseEnvironmentPolicyTool=Join-Path $Root 'tools\release_environment_policy.py'
function Read-ReleaseEnvironmentPolicy([string]$Phase){
  $raw=& $PythonExe $ReleaseEnvironmentPolicyTool --root $Root --working-dir $Root --working-dir $Tauri --working-dir $RustCore --json --require-clean 2>&1 | Out-String
  if($LASTEXITCODE -ne 0){ throw "Release environment/config policy failed during $Phase: $($raw.Trim())" }
  Assert-PythonIdentity "release environment policy $Phase"
  try { return ($raw.Trim() | ConvertFrom-Json) } catch { throw "Release environment/config policy emitted invalid JSON during $Phase." }
}
$initialReleaseEnvironmentPolicy=Read-ReleaseEnvironmentPolicy 'initialization'
if([int]$initialReleaseEnvironmentPolicy.policyVersion -ne 1 -or $initialReleaseEnvironmentPolicy.clean -ne $true){ throw 'Release environment policy did not report a clean V1 state.' }
function WriteNewUtf8([string]$PathValue,[string]$TextValue) {
  $stream=[System.IO.File]::Open($PathValue,[System.IO.FileMode]::CreateNew,[System.IO.FileAccess]::Write,[System.IO.FileShare]::None)
  try {
    $writer=New-Object System.IO.StreamWriter($stream,(New-Object System.Text.UTF8Encoding($false)))
    try { $writer.Write($TextValue); $writer.Flush(); $stream.Flush($true) } finally { $writer.Dispose() }
  } finally { $stream.Dispose() }
}
function CopyNew([string]$Source,[string]$Destination) {
  $input=[System.IO.File]::Open($Source,[System.IO.FileMode]::Open,[System.IO.FileAccess]::Read,[System.IO.FileShare]::Read)
  try {
    $output=[System.IO.File]::Open($Destination,[System.IO.FileMode]::CreateNew,[System.IO.FileAccess]::Write,[System.IO.FileShare]::None)
    try { $input.CopyTo($output); $output.Flush($true) } finally { $output.Dispose() }
  } finally { $input.Dispose() }
}
if (-not $EvidenceDir) { $EvidenceDir = Join-Path $Root ('release\windows\evidence\candidate-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')) }
if (Test-Path -LiteralPath $EvidenceDir) { throw 'Candidate evidence directory already exists; refusing overwrite/reuse.' }
$createdEvidence=$false
$createdBuildTarget=$false
$hadCargoTargetDir=Test-Path Env:CARGO_TARGET_DIR
$previousCargoTargetDir=$env:CARGO_TARGET_DIR
try {
New-Item -ItemType Directory -Path $EvidenceDir | Out-Null
$createdEvidence=$true
$candidateRunId=[guid]::NewGuid().ToString('D')
$BuildTargetDir=Join-Path ([System.IO.Path]::GetTempPath()) ('borion-desktop-target-' + $candidateRunId)
if(Test-Path -LiteralPath $BuildTargetDir){ throw 'Fresh isolated Cargo target directory unexpectedly already exists.' }
New-Item -ItemType Directory -Path $BuildTargetDir | Out-Null
$createdBuildTarget=$true
$env:CARGO_TARGET_DIR=$BuildTargetDir

$checkpointSourceBaseline=Join-Path $EvidenceDir 'checkpoint-source-baseline.json'
& $PythonExe (Join-Path $Root 'tools\verify_release_source_baseline.py') --candidate-run-id $candidateRunId --out $checkpointSourceBaseline
if ($LASTEXITCODE -ne 0) { throw 'Release source does not match the approved checkpoint whitelist.' }
Assert-PythonIdentity 'checkpoint source baseline'

$lock = Join-Path $Tauri 'Cargo.lock'
$coreLock = Join-Path $RustCore 'Cargo.lock'
$missingLocks=@()
if (-not (Test-Path -LiteralPath $lock)) { $missingLocks += 'native-tauri/Cargo.lock' }
if (-not (Test-Path -LiteralPath $coreLock)) { $missingLocks += 'native-rust/Cargo.lock' }
if ($missingLocks.Count -gt 0) { throw ('Cargo.lock file(s) missing: ' + ($missingLocks -join ', ') + '. Run PREPARAR_LOCKS_WINDOWS.cmd, review both printed hashes, then start a separate candidate build.') }
$lockBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $lock).Hash.ToLowerInvariant()
$coreLockBefore = (Get-FileHash -Algorithm SHA256 -LiteralPath $coreLock).Hash.ToLowerInvariant()
function Assert-LockHashes([string]$Phase) {
  $tauriNow=(Get-FileHash -Algorithm SHA256 -LiteralPath $lock).Hash.ToLowerInvariant()
  $rustNow=(Get-FileHash -Algorithm SHA256 -LiteralPath $coreLock).Hash.ToLowerInvariant()
  if ($tauriNow -ne $lockBefore) { throw "native-tauri/Cargo.lock changed during locked build phase '$Phase'." }
  if ($rustNow -ne $coreLockBefore) { throw "native-rust/Cargo.lock changed during locked build phase '$Phase'." }
}
Assert-LockHashes 'initial lock review'
$preflightEvidence=Join-Path $EvidenceDir 'native-build-preflight.json'
& $PythonExe (Join-Path $Root 'tools\native_build_preflight.py') --json --require-ready | Set-Content -Encoding UTF8 $preflightEvidence
if ($LASTEXITCODE -ne 0) { throw 'Frozen native-build preflight failed.' }
Assert-PythonIdentity 'native preflight'
try { $preflightData=Get-Content -Raw -LiteralPath $preflightEvidence | ConvertFrom-Json } catch { throw 'Frozen native-build preflight did not emit valid JSON evidence.' }
if([int]$preflightData.reportVersion -ne 4){ throw 'Frozen native-build preflight schema version is not V4.' }
$preflightTauriLock=$preflightData.cargoLocks.nativeTauri
$preflightRustLock=$preflightData.cargoLocks.nativeRust
if($preflightTauriLock.valid -ne $true -or [string]$preflightTauriLock.sha256 -ne $lockBefore){ throw 'native-tauri/Cargo.lock hash differs from same-run ready preflight.' }
if($preflightRustLock.valid -ne $true -or [string]$preflightRustLock.sha256 -ne $coreLockBefore){ throw 'native-rust/Cargo.lock hash differs from same-run ready preflight.' }
$releaseEnvironmentPolicy=$preflightData.releaseEnvironmentPolicy
if(-not $releaseEnvironmentPolicy -or [int]$releaseEnvironmentPolicy.policyVersion -ne 1 -or $releaseEnvironmentPolicy.clean -ne $true -or @($releaseEnvironmentPolicy.forbiddenEnvironmentOverrides).Count -ne 0 -or @($releaseEnvironmentPolicy.cargoConfigurationFiles).Count -ne 0 -or ([string]$releaseEnvironmentPolicy.environmentContextSha256 -notmatch '^[0-9a-f]{64}$')){ throw 'Frozen preflight release environment/config policy is not clean V1 evidence.' }
if([string]$initialReleaseEnvironmentPolicy.environmentContextSha256 -ne [string]$releaseEnvironmentPolicy.environmentContextSha256){ throw 'Release environment context changed between initialization and frozen preflight.' }
function Assert-ReleaseEnvironmentPolicy([string]$Phase){
  $now=Read-ReleaseEnvironmentPolicy $Phase
  if($now.clean -ne $true -or @($now.forbiddenEnvironmentOverrides).Count -ne 0 -or @($now.cargoConfigurationFiles).Count -ne 0){ throw "Release environment/config policy became dirty during $Phase." }
  if([string]$now.environmentContextSha256 -ne [string]$releaseEnvironmentPolicy.environmentContextSha256){ throw "Release environment context changed during $Phase." }
}
Assert-ReleaseEnvironmentPolicy 'post-preflight'
Assert-LockHashes 'native preflight'
function Assert-ToolExecutableIdentity([string]$Label,[string]$CommandName,$Expected){
  if(-not $Expected -or -not $Expected.path -or ([string]$Expected.sha256 -notmatch '^[0-9a-f]{64}$')){ throw "Frozen preflight executable identity missing for $Label." }
  $resolved=Get-Command $CommandName -CommandType Application -ErrorAction Stop | Select-Object -First 1
  if(-not $resolved -or -not $resolved.Source){ throw "Unable to resolve executable for $Label." }
  $actualPath=[System.IO.Path]::GetFullPath([string]$resolved.Source)
  $expectedPath=[System.IO.Path]::GetFullPath([string]$Expected.path)
  if(-not [string]::Equals($actualPath,$expectedPath,[System.StringComparison]::OrdinalIgnoreCase)){ throw "$Label executable path changed after frozen preflight." }
  $actualHash=(Get-FileHash -Algorithm SHA256 -LiteralPath $actualPath).Hash.ToLowerInvariant()
  if($actualHash -ne [string]$Expected.sha256){ throw "$Label executable SHA-256 changed after frozen preflight." }
}
function Assert-NativeToolchainExecutables([string]$Phase){
  Assert-ToolExecutableIdentity 'rustc' 'rustc' $preflightData.tools.rustc
  Assert-ToolExecutableIdentity 'cargo' 'cargo' $preflightData.tools.cargo
  Assert-ToolExecutableIdentity 'rustup' 'rustup' $preflightData.tools.rustup
  Assert-ToolExecutableIdentity 'cl' 'cl' $preflightData.tools.cl
  Assert-ToolExecutableIdentity 'link' 'link' $preflightData.tools.link
  Assert-ToolExecutableIdentity 'rc' 'rc' $preflightData.tools.rc
  Assert-ToolExecutableIdentity 'mt' 'mt' $preflightData.tools.mt
  Assert-ToolExecutableIdentity 'cargo-tauri' 'cargo-tauri' $preflightData.tools.'tauri-cli'
  Assert-ToolExecutableIdentity 'cargo-audit' 'cargo-audit' $preflightData.tools.'cargo-audit'
}
Assert-NativeToolchainExecutables 'post-preflight'
$toolchainExecutables=[ordered]@{
  rustc=[ordered]@{path=[string]$preflightData.tools.rustc.path;sha256=[string]$preflightData.tools.rustc.sha256}
  cargo=[ordered]@{path=[string]$preflightData.tools.cargo.path;sha256=[string]$preflightData.tools.cargo.sha256}
  rustup=[ordered]@{path=[string]$preflightData.tools.rustup.path;sha256=[string]$preflightData.tools.rustup.sha256}
  cl=[ordered]@{path=[string]$preflightData.tools.cl.path;sha256=[string]$preflightData.tools.cl.sha256}
  link=[ordered]@{path=[string]$preflightData.tools.link.path;sha256=[string]$preflightData.tools.link.sha256}
  rc=[ordered]@{path=[string]$preflightData.tools.rc.path;sha256=[string]$preflightData.tools.rc.sha256}
  mt=[ordered]@{path=[string]$preflightData.tools.mt.path;sha256=[string]$preflightData.tools.mt.sha256}
  tauriCli=[ordered]@{path=[string]$preflightData.tools.'tauri-cli'.path;sha256=[string]$preflightData.tools.'tauri-cli'.sha256}
  cargoAudit=[ordered]@{path=[string]$preflightData.tools.'cargo-audit'.path;sha256=[string]$preflightData.tools.'cargo-audit'.sha256}
}
$RustcExe=[System.IO.Path]::GetFullPath([string]$preflightData.tools.rustc.path)
$CargoExe=[System.IO.Path]::GetFullPath([string]$preflightData.tools.cargo.path)
$CargoTauriExe=[System.IO.Path]::GetFullPath([string]$preflightData.tools.'tauri-cli'.path)
$CargoAuditExe=[System.IO.Path]::GetFullPath([string]$preflightData.tools.'cargo-audit'.path)
$sourceProvenance=Join-Path $EvidenceDir 'build-source-provenance.json'
& $PythonExe (Join-Path $Root 'tools\build_source_provenance.py') --candidate-run-id $candidateRunId --out $sourceProvenance --require-cargo-lock
if ($LASTEXITCODE -ne 0) { throw 'Build source provenance sealing failed.' }
Assert-PythonIdentity 'source provenance'
Assert-LockHashes 'source provenance'
$rustcOutput=(& $RustcExe --version | Out-String).Trim()
if($LASTEXITCODE -ne 0 -or -not $rustcOutput){ throw 'rustc version capture failed after preflight.' }
$cargoOutput=(& $CargoExe --version | Out-String).Trim()
if($LASTEXITCODE -ne 0 -or -not $cargoOutput){ throw 'cargo version capture failed after preflight.' }
$tauriOutput=(& $CargoExe tauri --version | Out-String).Trim() # exact Cargo; cargo-tauri path/hash is separately frozen
if($LASTEXITCODE -ne 0 -or -not $tauriOutput){ throw 'cargo-tauri version capture failed after preflight.' }
$cargoAuditVersion=(& $CargoExe audit --version | Out-String).Trim() # exact Cargo; cargo-audit path/hash is separately frozen
if($LASTEXITCODE -ne 0 -or -not $cargoAuditVersion){ throw 'cargo audit is required by the frozen release security policy.' }
function SemVer([string]$Text,[string]$Label){ if($Text -notmatch '(\d+\.\d+\.\d+)'){ throw "Unable to parse semantic version for $Label." }; return $Matches[1] }
$toolchainVersions=[ordered]@{rustc=(SemVer $rustcOutput 'rustc');cargo=(SemVer $cargoOutput 'cargo');tauriCli=(SemVer $tauriOutput 'cargo-tauri');cargoAudit=(SemVer $cargoAuditVersion 'cargo-audit')}
if($toolchainVersions.rustc -ne [string]$preflightData.tools.rustc.version){ throw 'rustc version changed between frozen preflight and candidate build.' }
if($toolchainVersions.cargo -ne [string]$preflightData.tools.cargo.version){ throw 'cargo version changed between frozen preflight and candidate build.' }
if($toolchainVersions.tauriCli -ne [string]$preflightData.tools.'tauri-cli'.version){ throw 'cargo-tauri version changed between frozen preflight and candidate build.' }
if($toolchainVersions.cargoAudit -ne [string]$preflightData.tools.'cargo-audit'.version){ throw 'cargo-audit version changed between frozen preflight and candidate build.' }
Assert-LockHashes 'toolchain continuity'
function RunCargoAudit([string]$WorkingDir,[string]$JsonPath,[string]$StderrPath,[string]$Label) {
  $auditProc=Start-Process -FilePath $CargoExe -ArgumentList @('audit','--json') -WorkingDirectory $WorkingDir -NoNewWindow -Wait -PassThru -RedirectStandardOutput $JsonPath -RedirectStandardError $StderrPath
  if($auditProc.ExitCode -ne 0){ throw "cargo audit failed for $Label with exit code $($auditProc.ExitCode)." }
  try { $auditJson=Get-Content -Raw -LiteralPath $JsonPath | ConvertFrom-Json } catch { throw "cargo audit did not emit valid JSON evidence for $Label." }
  if(-not $auditJson.vulnerabilities -or $auditJson.vulnerabilities.found -ne $false -or [int]$auditJson.vulnerabilities.count -ne 0){ throw "cargo audit reported one or more vulnerable dependencies for $Label." }
}
$cargoAudit=Join-Path $EvidenceDir 'cargo-audit.json'
$cargoAuditStderr=Join-Path $EvidenceDir 'cargo-audit.stderr.txt'
$nativeRustCargoAudit=Join-Path $EvidenceDir 'cargo-audit-native-rust.json'
$nativeRustCargoAuditStderr=Join-Path $EvidenceDir 'cargo-audit-native-rust.stderr.txt'
RunCargoAudit $Tauri $cargoAudit $cargoAuditStderr 'native-tauri'
RunCargoAudit $RustCore $nativeRustCargoAudit $nativeRustCargoAuditStderr 'native-rust'
Assert-LockHashes 'dual cargo audit'
Assert-ReleaseEnvironmentPolicy 'dual cargo audit'

& $CargoExe test --manifest-path (Join-Path $RustCore 'Cargo.toml') --locked
if ($LASTEXITCODE -ne 0) { throw 'native-rust cargo test failed' }
Assert-LockHashes 'native-rust cargo test'
Assert-ReleaseEnvironmentPolicy 'native-rust cargo test'
& (Join-Path $ScriptDir 'run_compiled_command_smoke.ps1') -EvidenceDir $EvidenceDir -AppendToCandidateEvidence -CandidateRunId $candidateRunId -PythonExe $PythonExe -PythonSha256 $pythonExeSha256Before -CargoExe $CargoExe -CargoSha256 ([string]$preflightData.tools.cargo.sha256)
if ($LASTEXITCODE -ne 0) { throw 'compiled command smoke/evidence failed' }
Assert-LockHashes 'compiled command smoke'
Assert-ReleaseEnvironmentPolicy 'compiled command smoke'
$capability=Join-Path $Tauri 'capabilities\main.json'
$capabilityBackup=Join-Path $EvidenceDir 'main-capability.pre-promotion.json'
Copy-Item -LiteralPath $capability -Destination $capabilityBackup -Force
$aclAudit=Join-Path $EvidenceDir 'acl-promotion.json'
& $PythonExe (Join-Path $Root 'tools\promote_acl_from_evidence.py') --evidence (Join-Path $EvidenceDir 'compiled-command-smoke.json') --out $capability --audit-out $aclAudit --candidate-run-id $candidateRunId
if ($LASTEXITCODE -ne 0) { Copy-Item -LiteralPath $capabilityBackup -Destination $capability -Force; throw 'ACL promotion from compiled evidence failed' }
Assert-PythonIdentity 'ACL promotion helper'
Assert-LockHashes 'ACL promotion'
Assert-ReleaseEnvironmentPolicy 'ACL promotion'
try {
& $CargoExe check --manifest-path (Join-Path $Tauri 'Cargo.toml') --locked --target x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { throw 'native-tauri cargo check failed' }
Assert-LockHashes 'native-tauri cargo check'
Assert-ReleaseEnvironmentPolicy 'native-tauri cargo check'
Push-Location $Tauri
try {
  $nsisOutputBefore = Join-Path $BuildTargetDir 'x86_64-pc-windows-msvc\release\bundle\nsis'
  if (Test-Path -LiteralPath $nsisOutputBefore) { throw 'Fresh isolated Cargo target unexpectedly contains a pre-existing NSIS output.' }
  & $CargoExe tauri build --bundles nsis --target x86_64-pc-windows-msvc
  if ($LASTEXITCODE -ne 0) { throw 'Tauri NSIS build failed' }
  Assert-LockHashes 'Tauri NSIS build'
  Assert-NativeToolchainExecutables 'post-NSIS'
  Assert-ReleaseEnvironmentPolicy 'post-NSIS'
} finally {
  Pop-Location
}
} finally {
  Copy-Item -LiteralPath $capabilityBackup -Destination $capability -Force
}

$lockAfter = (Get-FileHash -Algorithm SHA256 -LiteralPath $lock).Hash.ToLowerInvariant()
$coreLockAfter = (Get-FileHash -Algorithm SHA256 -LiteralPath $coreLock).Hash.ToLowerInvariant()
if ($lockBefore -ne $lockAfter) { throw 'native-tauri/Cargo.lock changed during locked build.' }
if ($coreLockBefore -ne $coreLockAfter) { throw 'native-rust/Cargo.lock changed during locked build.' }
$metadataRaw = & $CargoExe metadata --no-deps --format-version 1 --locked --manifest-path (Join-Path $Tauri 'Cargo.toml')
if ($LASTEXITCODE -ne 0) { throw 'cargo metadata failed while resolving the exact Tauri binary target.' }
$metadata = $metadataRaw | ConvertFrom-Json
$manifestPath = [System.IO.Path]::GetFullPath((Join-Path $Tauri 'Cargo.toml'))
$package = @($metadata.packages | Where-Object { [System.IO.Path]::GetFullPath([string]$_.manifest_path) -eq $manifestPath })
if ($package.Count -ne 1) { throw 'Could not resolve exactly one native-tauri package from cargo metadata.' }
$binTargets = @($package[0].targets | Where-Object { $_.kind -contains 'bin' })
if ($binTargets.Count -ne 1) { throw 'Borion release build requires exactly one native-tauri binary target.' }
Assert-LockHashes 'cargo metadata'
Assert-NativeToolchainExecutables 'cargo metadata'
Assert-ReleaseEnvironmentPolicy 'cargo metadata'
Assert-PythonIdentity 'cargo metadata'
$exePath = Join-Path $BuildTargetDir ('x86_64-pc-windows-msvc\release\' + [string]$binTargets[0].name + '.exe')
if (-not (Test-Path -LiteralPath $exePath)) { throw "Expected exact Tauri binary was not produced: $exePath" }
$exe = Get-Item -LiteralPath $exePath
$nsisDir = Join-Path $BuildTargetDir 'x86_64-pc-windows-msvc\release\bundle\nsis'
$installers = @(Get-ChildItem $nsisDir -Filter '*.exe' -File -ErrorAction SilentlyContinue)
if ($installers.Count -ne 1) { throw "Expected exactly one NSIS installer, found $($installers.Count)." }
$installer = $installers[0]
$unsignedArtifactDir=Join-Path $EvidenceDir 'unsigned-artifacts'
New-Item -ItemType Directory -Path $unsignedArtifactDir | Out-Null
$stagedExe=Join-Path $unsignedArtifactDir 'borion-finance.exe'
$stagedInstaller=Join-Path $unsignedArtifactDir 'borion-finance-setup.exe'
CopyNew $exe.FullName $stagedExe
CopyNew $installer.FullName $stagedInstaller
$exe=Get-Item -LiteralPath $stagedExe
$installer=Get-Item -LiteralPath $stagedInstaller

function Artifact([System.IO.FileInfo]$Item) {
  $sig = Get-AuthenticodeSignature -LiteralPath $Item.FullName
  $peJson = & $PythonExe (Join-Path $Root 'tools\pe_authenticode_content_hash.py') $Item.FullName --json
  if ($LASTEXITCODE -ne 0) { throw "PE content fingerprint failed: $($Item.FullName)" }
  Assert-PythonIdentity 'PE content fingerprint helper'
  $pe = $peJson | ConvertFrom-Json
  return [ordered]@{ path=$Item.FullName; size=$Item.Length; sha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $Item.FullName).Hash.ToLowerInvariant(); unsignedContentSha256=$pe.unsignedContentSha256; signatureStatus=[string]$sig.Status; signer=if($sig.SignerCertificate){$sig.SignerCertificate.Subject}else{$null} }
}
$exeInfo=Artifact $exe; $installerInfo=Artifact $installer
if ($RequireAuthenticode -and (($exeInfo.signatureStatus -ne 'Valid') -or ($installerInfo.signatureStatus -ne 'Valid'))) { throw 'Authenticode signature is required but candidate artifacts are not Valid.' }
& $PythonExe (Join-Path $Root 'tools\build_source_provenance.py') --verify $sourceProvenance --require-cargo-lock
if ($LASTEXITCODE -ne 0) { throw 'Release source changed during candidate build.' }
Assert-PythonIdentity 'final source provenance verification'
Assert-LockHashes 'final evidence report'
Assert-NativeToolchainExecutables 'final evidence report'
Assert-ReleaseEnvironmentPolicy 'final evidence report'
$compiledSmokeEvidence=Join-Path $EvidenceDir 'compiled-command-smoke.json'
if (-not (Test-Path -LiteralPath $compiledSmokeEvidence)) { throw 'Compiled command smoke evidence missing after candidate build.' }
$report=[ordered]@{ evidenceVersion=4; candidateRunId=$candidateRunId; status='candidate-not-release'; checkpointSourceBaselineEvidence=$checkpointSourceBaseline; checkpointSourceBaselineEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $checkpointSourceBaseline).Hash.ToLowerInvariant(); isolatedCargoTarget=$true; unsignedArtifactsStaged=$true; builtAtUtc=(Get-Date).ToUniversalTime().ToString('o'); cargoLockSha256=$lockAfter; nativeRustCargoLockSha256=$coreLockAfter; preflightCargoLockSha256=[string]$preflightTauriLock.sha256; preflightNativeRustCargoLockSha256=[string]$preflightRustLock.sha256; cargoAuditEvidence=$cargoAudit; cargoAuditEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $cargoAudit).Hash.ToLowerInvariant(); cargoAuditStderrEvidence=$cargoAuditStderr; cargoAuditStderrSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $cargoAuditStderr).Hash.ToLowerInvariant(); nativeRustCargoAuditEvidence=$nativeRustCargoAudit; nativeRustCargoAuditEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $nativeRustCargoAudit).Hash.ToLowerInvariant(); nativeRustCargoAuditStderrEvidence=$nativeRustCargoAuditStderr; nativeRustCargoAuditStderrSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $nativeRustCargoAuditStderr).Hash.ToLowerInvariant(); cargoAuditVersion=$cargoAuditVersion; rustc=$rustcOutput; cargo=$cargoOutput; tauri=$tauriOutput; toolchainVersions=$toolchainVersions; toolchainExecutables=$toolchainExecutables; releaseEnvironmentPolicy=$releaseEnvironmentPolicy; forbiddenCargoEnvironmentOverrides=@(); pythonInterpreter=[ordered]@{path=$PythonExe;version=$pythonVersionOutput;sha256=$pythonExeSha256Before}; nativeBuildPreflightEvidence=$preflightEvidence; nativeBuildPreflightEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $EvidenceDir 'native-build-preflight.json')).Hash.ToLowerInvariant(); sourceProvenanceEvidence=$sourceProvenance; sourceProvenanceEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $sourceProvenance).Hash.ToLowerInvariant(); exe=$exeInfo; installer=$installerInfo; compiledCommandSmokeEvidence=$compiledSmokeEvidence; compiledCommandSmokeEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $compiledSmokeEvidence).Hash.ToLowerInvariant(); aclPromotionEvidence=$aclAudit; aclPromotionEvidenceSha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $aclAudit).Hash.ToLowerInvariant(); note='A successful build is not release approval. WIN-01..WIN-20, updater rollback and signing evidence remain separate gates.' }
WriteNewUtf8 (Join-Path $EvidenceDir 'candidate-build.json') (($report | ConvertTo-Json -Depth 8) + [Environment]::NewLine)
Write-Host "Candidate built and evidence written to $EvidenceDir"
} catch {
  if($createdEvidence -and (Test-Path -LiteralPath $EvidenceDir)){ Remove-Item -LiteralPath $EvidenceDir -Recurse -Force -ErrorAction SilentlyContinue }
  throw
} finally {
  if($createdBuildTarget -and $BuildTargetDir -and (Test-Path -LiteralPath $BuildTargetDir)){ Remove-Item -LiteralPath $BuildTargetDir -Recurse -Force -ErrorAction SilentlyContinue }
  if($hadCargoTargetDir){ $env:CARGO_TARGET_DIR=$previousCargoTargetDir } else { Remove-Item Env:CARGO_TARGET_DIR -ErrorAction SilentlyContinue }
}
