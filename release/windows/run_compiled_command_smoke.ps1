param(
  [string]$EvidenceDir = "",
  [switch]$AppendToCandidateEvidence,
  [string]$CandidateRunId = "",
  [Parameter(Mandatory=$true)][string]$PythonExe,
  [Parameter(Mandatory=$true)][string]$PythonSha256,
  [Parameter(Mandatory=$true)][string]$CargoExe,
  [Parameter(Mandatory=$true)][string]$CargoSha256
)
$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = (Resolve-Path (Join-Path $ScriptDir '..\..')).Path
$Tauri = Join-Path $Root 'native-tauri'
$IsWindowsHost = ($env:OS -eq 'Windows_NT')
if (-not $IsWindowsHost) { throw 'Compiled command smoke is Windows-only.' }
$PythonExe=[System.IO.Path]::GetFullPath($PythonExe)
$CargoExe=[System.IO.Path]::GetFullPath($CargoExe)
function Assert-BoundExecutable([string]$Label,[string]$PathValue,[string]$ExpectedSha256){
  if($ExpectedSha256 -notmatch '^[0-9a-f]{64}$'){ throw "$Label expected SHA-256 is invalid." }
  if(-not (Test-Path -LiteralPath $PathValue -PathType Leaf)){ throw "$Label executable missing: $PathValue" }
  $actual=(Get-FileHash -Algorithm SHA256 -LiteralPath $PathValue).Hash.ToLowerInvariant()
  if($actual -ne $ExpectedSha256){ throw "$Label executable SHA-256 differs from candidate binding." }
}
Assert-BoundExecutable 'Python' $PythonExe $PythonSha256
Assert-BoundExecutable 'Cargo' $CargoExe $CargoSha256
$parsedCandidateRunId=[guid]::Empty
if($CandidateRunId){ if(-not [guid]::TryParse($CandidateRunId,[ref]$parsedCandidateRunId)){ throw 'CandidateRunId must be a valid GUID.' }; $CandidateRunId=$parsedCandidateRunId.ToString('D') } else { $CandidateRunId=[guid]::NewGuid().ToString('D') }
if (-not $EvidenceDir) { $EvidenceDir = Join-Path $Root ('release\windows\evidence\compiled-smoke-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')) }
if ($AppendToCandidateEvidence) {
  if (-not (Test-Path -LiteralPath $EvidenceDir)) { throw 'Candidate evidence directory must already exist in append mode.' }
} else {
  if (Test-Path -LiteralPath $EvidenceDir) { throw 'Compiled-smoke evidence directory already exists; refusing overwrite/reuse.' }
  New-Item -ItemType Directory -Path $EvidenceDir | Out-Null
}
$ReservedOutputs=@('compiled-native-build-preflight.json','python-oracle-contract-v4.txt','cargo-test.stdout.txt','cargo-test.stderr.txt','compiled-command-smoke.transcript.txt','compiled-command-smoke.json')
foreach($name in $ReservedOutputs){ if(Test-Path -LiteralPath (Join-Path $EvidenceDir $name)){ throw "Compiled-smoke evidence output already exists: $name" } }
$lock = Join-Path $Tauri 'Cargo.lock'
$coreLock = Join-Path $Root 'native-rust\Cargo.lock'
if (-not (Test-Path -LiteralPath $lock)) { throw 'native-tauri/Cargo.lock missing; compiled smoke refuses an unlocked dependency graph.' }
if (-not (Test-Path -LiteralPath $coreLock)) { throw 'native-rust/Cargo.lock missing; compiled smoke refuses an unlocked dependency graph.' }
& $PythonExe (Join-Path $Root 'tools\native_build_preflight.py') --json --require-ready | Set-Content -Encoding UTF8 (Join-Path $EvidenceDir 'compiled-native-build-preflight.json')
if ($LASTEXITCODE -ne 0) { throw 'Frozen native-build preflight failed.' }
& $PythonExe (Join-Path $Root 'tools\verify_port_contract.py') | Set-Content -Encoding UTF8 (Join-Path $EvidenceDir 'python-oracle-contract-v4.txt')
if ($LASTEXITCODE -ne 0) { throw 'Live Python oracle no longer reproduces the frozen contract-v4 vectors.' }
$before=(Get-FileHash -Algorithm SHA256 -LiteralPath $lock).Hash.ToLowerInvariant()
$coreBefore=(Get-FileHash -Algorithm SHA256 -LiteralPath $coreLock).Hash.ToLowerInvariant()
$stdout=Join-Path $EvidenceDir 'cargo-test.stdout.txt'
$stderr=Join-Path $EvidenceDir 'cargo-test.stderr.txt'
$transcript=Join-Path $EvidenceDir 'compiled-command-smoke.transcript.txt'
$args=@('test','--release','--locked','--target','x86_64-pc-windows-msvc','--','--nocapture')
Assert-BoundExecutable 'Python' $PythonExe $PythonSha256
Assert-BoundExecutable 'Cargo' $CargoExe $CargoSha256
$proc=Start-Process -FilePath $CargoExe -ArgumentList $args -WorkingDirectory $Tauri -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
Get-Content -LiteralPath $stdout,$stderr | Set-Content -Encoding UTF8 $transcript
if ($proc.ExitCode -ne 0) { throw "native-tauri cargo test failed with exit code $($proc.ExitCode)" }
$after=(Get-FileHash -Algorithm SHA256 -LiteralPath $lock).Hash.ToLowerInvariant()
$coreAfter=(Get-FileHash -Algorithm SHA256 -LiteralPath $coreLock).Hash.ToLowerInvariant()
if ($before -ne $after) { throw 'native-tauri/Cargo.lock changed during compiled command smoke.' }
if ($coreBefore -ne $coreAfter) { throw 'native-rust/Cargo.lock changed during compiled command smoke.' }
$out=Join-Path $EvidenceDir 'compiled-command-smoke.json'
$vectorHash=(Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Root 'port-contract\core-v6-vectors.json')).Hash.ToLowerInvariant()
$matrixHash=(Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Root 'release\NATIVE_PORT_MATRIX.json')).Hash.ToLowerInvariant()
Assert-BoundExecutable 'Python' $PythonExe $PythonSha256
Assert-BoundExecutable 'Cargo' $CargoExe $CargoSha256
& $PythonExe (Join-Path $Root 'tools\verify_compiled_smoke_evidence.py') --transcript $transcript --out $out --oracle-contract-verified --candidate-run-id $CandidateRunId --cargo-lock-sha256 $after --native-rust-cargo-lock-sha256 $coreAfter --contract-vector-sha256 $vectorHash --native-matrix-sha256 $matrixHash
if ($LASTEXITCODE -ne 0) { throw 'Compiled command evidence verification failed.' }
Assert-BoundExecutable 'Python' $PythonExe $PythonSha256
Assert-BoundExecutable 'Cargo' $CargoExe $CargoSha256
Write-Host "Compiled command smoke evidence written to $out"
