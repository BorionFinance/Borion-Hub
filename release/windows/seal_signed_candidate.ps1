param(
  [Parameter(Mandatory=$true)][string]$CandidateBuild,
  [Parameter(Mandatory=$true)][string]$SignedExe,
  [Parameter(Mandatory=$true)][string]$SignedInstaller,
  [Parameter(Mandatory=$true)][string]$EvidenceDir
)
$ErrorActionPreference='Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = (Resolve-Path (Join-Path $ScriptDir '..\..')).Path
if ($env:OS -ne 'Windows_NT') { throw 'Signed candidate sealing is Windows-only.' }
foreach($p in @($CandidateBuild,$SignedExe,$SignedInstaller)){ if(-not (Test-Path -LiteralPath $p -PathType Leaf)){ throw "Required file missing: $p" } }
if(Test-Path -LiteralPath $EvidenceDir){ throw 'Signed evidence directory already exists; refusing overwrite/reuse.' }

function Sha256([string]$p){ return (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLowerInvariant() }
function CopyNew([string]$Source,[string]$Destination){
  $input=[System.IO.File]::Open($Source,[System.IO.FileMode]::Open,[System.IO.FileAccess]::Read,[System.IO.FileShare]::Read)
  try {
    $output=[System.IO.File]::Open($Destination,[System.IO.FileMode]::CreateNew,[System.IO.FileAccess]::Write,[System.IO.FileShare]::None)
    try { $input.CopyTo($output); $output.Flush($true) } finally { $output.Dispose() }
  } finally { $input.Dispose() }
}
function WriteNewUtf8([string]$PathValue,[string]$TextValue) {
  $stream=[System.IO.File]::Open($PathValue,[System.IO.FileMode]::CreateNew,[System.IO.FileAccess]::Write,[System.IO.FileShare]::None)
  try {
    $writer=New-Object System.IO.StreamWriter($stream,(New-Object System.Text.UTF8Encoding($false)))
    try { $writer.Write($TextValue); $writer.Flush(); $stream.Flush($true) } finally { $writer.Dispose() }
  } finally { $stream.Dispose() }
}
function RequireValidSignature([string]$p){
  $sig=Get-AuthenticodeSignature -LiteralPath $p
  if([string]$sig.Status -ne 'Valid'){ throw "Authenticode signature is not Valid: $p ($($sig.Status))" }
  if(-not $sig.SignerCertificate){ throw "Authenticode signature has no signer certificate: $p" }
  if(-not $sig.TimeStamperCertificate){ throw "Authenticode signature lacks a trusted timestamp certificate: $p" }
  return $sig
}
function Assert-CandidatePythonIdentity([string]$Phase){
  if(-not $CandidatePythonExe -or -not (Test-Path -LiteralPath $CandidatePythonExe -PathType Leaf)){ throw "Candidate-bound Python interpreter missing during $Phase." }
  $actual=(Get-FileHash -Algorithm SHA256 -LiteralPath $CandidatePythonExe).Hash.ToLowerInvariant()
  if($actual -ne $CandidatePythonSha256){ throw "Candidate-bound Python interpreter SHA-256 changed during $Phase." }
  $version=(& $CandidatePythonExe --version 2>&1 | Out-String).Trim()
  if($LASTEXITCODE -ne 0 -or $version -ne $CandidatePythonVersion){ throw "Candidate-bound Python interpreter version changed during $Phase." }
}
function PeIdentity([string]$p){
  Assert-CandidatePythonIdentity 'PE identity calculation'
  $raw=& $CandidatePythonExe (Join-Path $Root 'tools\pe_authenticode_content_hash.py') $p --json
  if($LASTEXITCODE -ne 0){ throw "PE content fingerprint failed: $p" }
  Assert-CandidatePythonIdentity 'PE identity calculation completion'
  return ($raw | ConvertFrom-Json)
}

$candidate=Get-Content -Raw -LiteralPath $CandidateBuild | ConvertFrom-Json
if($candidate.evidenceVersion -ne 4 -or [string]$candidate.status -ne 'candidate-not-release'){ throw 'Candidate build evidence version/status invalid; V69 requires evidenceVersion=4 candidate-not-release.' }
if(-not $candidate.candidateRunId){ throw 'Candidate build evidence lacks candidateRunId.' }
$parsedRunId=[guid]::Empty
if(-not [guid]::TryParse([string]$candidate.candidateRunId,[ref]$parsedRunId)){ throw 'Candidate build candidateRunId is not a valid GUID.' }
if(-not $candidate.cargoLockSha256 -or -not $candidate.nativeRustCargoLockSha256){ throw 'Candidate build evidence lacks one or both Cargo.lock hashes.' }
if(-not $candidate.compiledCommandSmokeEvidenceSha256 -or -not $candidate.aclPromotionEvidenceSha256){ throw 'Candidate build evidence lacks same-run compiled-smoke/ACL hashes.' }
if(-not $candidate.compiledCommandSmokeEvidence -or -not $candidate.aclPromotionEvidence){ throw 'Candidate build evidence lacks source paths for compiled-smoke/ACL evidence.' }
if(-not $candidate.checkpointSourceBaselineEvidence -or -not $candidate.checkpointSourceBaselineEvidenceSha256){ throw 'Candidate build evidence lacks approved-checkpoint source baseline.' }
if(-not $candidate.sourceProvenanceEvidence -or -not $candidate.sourceProvenanceEvidenceSha256 -or -not $candidate.nativeBuildPreflightEvidence -or -not $candidate.nativeBuildPreflightEvidenceSha256){ throw 'Candidate build evidence lacks source/preflight provenance.' }
if(-not $candidate.toolchainVersions -or -not $candidate.toolchainVersions.rustc -or -not $candidate.toolchainVersions.cargo -or -not $candidate.toolchainVersions.tauriCli -or -not $candidate.toolchainVersions.cargoAudit){ throw 'Candidate build evidence lacks same-run toolchain version continuity.' }
if(-not $candidate.pythonInterpreter -or -not $candidate.pythonInterpreter.path -or -not $candidate.pythonInterpreter.version -or ([string]$candidate.pythonInterpreter.sha256 -notmatch '^[0-9a-f]{64}$')){ throw 'Candidate build evidence lacks same-run Python interpreter identity.' }
$CandidatePythonExe=[System.IO.Path]::GetFullPath([string]$candidate.pythonInterpreter.path)
$CandidatePythonSha256=[string]$candidate.pythonInterpreter.sha256
$CandidatePythonVersion=[string]$candidate.pythonInterpreter.version
Assert-CandidatePythonIdentity 'signed-candidate initialization'
if(-not $candidate.toolchainExecutables -or -not $candidate.toolchainExecutables.rustc.sha256 -or -not $candidate.toolchainExecutables.cargo.sha256 -or -not $candidate.toolchainExecutables.cl.sha256 -or -not $candidate.toolchainExecutables.link.sha256 -or -not $candidate.toolchainExecutables.rc.sha256 -or -not $candidate.toolchainExecutables.mt.sha256 -or -not $candidate.toolchainExecutables.tauriCli.sha256 -or -not $candidate.toolchainExecutables.cargoAudit.sha256){ throw 'Candidate build evidence lacks frozen tool executable identities.' }
if(-not $candidate.releaseEnvironmentPolicy -or [int]$candidate.releaseEnvironmentPolicy.policyVersion -ne 1 -or $candidate.releaseEnvironmentPolicy.clean -ne $true -or @($candidate.releaseEnvironmentPolicy.forbiddenEnvironmentOverrides).Count -ne 0 -or @($candidate.releaseEnvironmentPolicy.cargoConfigurationFiles).Count -ne 0){ throw 'Candidate build evidence lacks a clean release environment/config policy.' }
if(-not $candidate.cargoAuditEvidence -or -not $candidate.cargoAuditEvidenceSha256 -or -not $candidate.cargoAuditStderrEvidence -or -not $candidate.cargoAuditStderrSha256 -or -not $candidate.nativeRustCargoAuditEvidence -or -not $candidate.nativeRustCargoAuditEvidenceSha256 -or -not $candidate.nativeRustCargoAuditStderrEvidence -or -not $candidate.nativeRustCargoAuditStderrSha256 -or -not $candidate.cargoAuditVersion){ throw 'Candidate build evidence lacks mandatory dual-graph cargo-audit provenance.' }
if(-not $candidate.exe.unsignedContentSha256 -or -not $candidate.installer.unsignedContentSha256){ throw 'Candidate build evidence lacks Authenticode-stable PE content fingerprints.' }
$candidateRoot=[System.IO.Path]::GetFullPath((Split-Path -Parent $CandidateBuild))
$candidateBuildFull=[System.IO.Path]::GetFullPath($CandidateBuild)
if($candidateBuildFull -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'candidate-build.json'))){ throw 'CandidateBuild must be the exact staging-root candidate-build.json.' }
$expectedUnsignedExe=[System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'unsigned-artifacts\borion-finance.exe'))
$expectedUnsignedInstaller=[System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'unsigned-artifacts\borion-finance-setup.exe'))
if([System.IO.Path]::GetFullPath([string]$candidate.exe.path) -ne $expectedUnsignedExe -or [System.IO.Path]::GetFullPath([string]$candidate.installer.path) -ne $expectedUnsignedInstaller){ throw 'Candidate artifact paths are not the exact staging-root unsigned-artifacts files.' }
if([System.IO.Path]::GetFullPath($SignedExe) -ne $expectedUnsignedExe -or [System.IO.Path]::GetFullPath($SignedInstaller) -ne $expectedUnsignedInstaller){ throw 'Sign the exact staged candidate EXE and installer in place; substituted signed paths are forbidden.' }
$compiledSource=[System.IO.Path]::GetFullPath([string]$candidate.compiledCommandSmokeEvidence)
$aclSource=[System.IO.Path]::GetFullPath([string]$candidate.aclPromotionEvidence)
$checkpointBaselineSource=[System.IO.Path]::GetFullPath([string]$candidate.checkpointSourceBaselineEvidence)
$sourceProv=[System.IO.Path]::GetFullPath([string]$candidate.sourceProvenanceEvidence)
$preflightSource=[System.IO.Path]::GetFullPath([string]$candidate.nativeBuildPreflightEvidence)
$auditSource=[System.IO.Path]::GetFullPath([string]$candidate.cargoAuditEvidence)
$auditStderrSource=[System.IO.Path]::GetFullPath([string]$candidate.cargoAuditStderrEvidence)
$nativeRustAuditSource=[System.IO.Path]::GetFullPath([string]$candidate.nativeRustCargoAuditEvidence)
$nativeRustAuditStderrSource=[System.IO.Path]::GetFullPath([string]$candidate.nativeRustCargoAuditStderrEvidence)
if($compiledSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'compiled-command-smoke.json'))){ throw 'Candidate compiled-smoke provenance must be the exact staging-root compiled-command-smoke.json.' }
if($aclSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'acl-promotion.json'))){ throw 'Candidate ACL provenance must be the exact staging-root acl-promotion.json.' }
if($checkpointBaselineSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'checkpoint-source-baseline.json'))){ throw 'Candidate checkpoint baseline must be exact staging-root checkpoint-source-baseline.json.' }
if($sourceProv -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'build-source-provenance.json'))){ throw 'Candidate source provenance must be exact staging-root build-source-provenance.json.' }
if($preflightSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'native-build-preflight.json'))){ throw 'Candidate preflight provenance must be exact staging-root native-build-preflight.json.' }
if($auditSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'cargo-audit.json'))){ throw 'Candidate cargo-audit provenance must be exact staging-root cargo-audit.json.' }
if($auditStderrSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'cargo-audit.stderr.txt'))){ throw 'Candidate cargo-audit stderr provenance must be exact staging-root cargo-audit.stderr.txt.' }
if($nativeRustAuditSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'cargo-audit-native-rust.json'))){ throw 'Candidate native-rust cargo-audit provenance must be exact staging-root cargo-audit-native-rust.json.' }
if($nativeRustAuditStderrSource -ne [System.IO.Path]::GetFullPath((Join-Path $candidateRoot 'cargo-audit-native-rust.stderr.txt'))){ throw 'Candidate native-rust cargo-audit stderr provenance must be exact staging-root cargo-audit-native-rust.stderr.txt.' }
foreach($p in @($compiledSource,$aclSource,$checkpointBaselineSource,$sourceProv,$preflightSource,$auditSource,$auditStderrSource,$nativeRustAuditSource,$nativeRustAuditStderrSource)){ if(-not (Test-Path -LiteralPath $p -PathType Leaf)){ throw "Candidate provenance file missing: $p" } }
if((Sha256 $compiledSource) -ne [string]$candidate.compiledCommandSmokeEvidenceSha256){ throw 'Candidate compiled-smoke evidence changed before signed sealing.' }
if((Sha256 $aclSource) -ne [string]$candidate.aclPromotionEvidenceSha256){ throw 'Candidate ACL-promotion evidence changed before signed sealing.' }
if((Sha256 $checkpointBaselineSource) -ne [string]$candidate.checkpointSourceBaselineEvidenceSha256){ throw 'Candidate checkpoint source baseline changed before signed sealing.' }
if((Sha256 $sourceProv) -ne [string]$candidate.sourceProvenanceEvidenceSha256){ throw 'Candidate source provenance changed before signed sealing.' }
if((Sha256 $preflightSource) -ne [string]$candidate.nativeBuildPreflightEvidenceSha256){ throw 'Candidate native preflight evidence changed before signed sealing.' }
if((Sha256 $auditSource) -ne [string]$candidate.cargoAuditEvidenceSha256){ throw 'Candidate cargo-audit evidence changed before signed sealing.' }
if((Sha256 $auditStderrSource) -ne [string]$candidate.cargoAuditStderrSha256){ throw 'Candidate cargo-audit stderr changed before signed sealing.' }
if((Sha256 $nativeRustAuditSource) -ne [string]$candidate.nativeRustCargoAuditEvidenceSha256){ throw 'Candidate native-rust cargo-audit evidence changed before signed sealing.' }
if((Sha256 $nativeRustAuditStderrSource) -ne [string]$candidate.nativeRustCargoAuditStderrSha256){ throw 'Candidate native-rust cargo-audit stderr changed before signed sealing.' }
$compiledEvidence=Get-Content -Raw -LiteralPath $compiledSource | ConvertFrom-Json
$aclEvidence=Get-Content -Raw -LiteralPath $aclSource | ConvertFrom-Json
if([string]$compiledEvidence.candidateRunId -ne [string]$candidate.candidateRunId){ throw 'Compiled-smoke candidateRunId differs from candidate build.' }
if($aclEvidence.promotionVersion -ne 2 -or [string]$aclEvidence.candidateRunId -ne [string]$candidate.candidateRunId){ throw 'ACL promotion audit is not V75 same-run evidence.' }
if([string]$aclEvidence.evidenceSha256 -ne (Sha256 $compiledSource)){ throw 'ACL promotion audit is not bound to the exact compiled-smoke evidence.' }

$exeSig=RequireValidSignature $SignedExe
$installerSig=RequireValidSignature $SignedInstaller
if($exeSig.SignerCertificate.Thumbprint -ne $installerSig.SignerCertificate.Thumbprint){ throw 'Signed EXE and installer must use the same Authenticode signing certificate.' }
$signedExeIdentity=PeIdentity $SignedExe; $signedInstallerIdentity=PeIdentity $SignedInstaller
if($signedExeIdentity.unsignedContentSha256 -ne $candidate.exe.unsignedContentSha256){ throw 'Signed EXE content does not match the unsigned candidate build.' }
if($signedInstallerIdentity.unsignedContentSha256 -ne $candidate.installer.unsignedContentSha256){ throw 'Signed installer content does not match the unsigned candidate build.' }

$created=$false
try {
  New-Item -ItemType Directory -Path $EvidenceDir | Out-Null; $created=$true
  $ArtifactDir=Join-Path $EvidenceDir 'artifacts'; New-Item -ItemType Directory -Path $ArtifactDir | Out-Null
  # V63: assemble the complete final evidence root from the exact candidate run.
  $candidateCopy=Join-Path $EvidenceDir 'candidate-build.json'; CopyNew $CandidateBuild $candidateCopy
  $compiledCopy=Join-Path $EvidenceDir 'compiled-command-smoke.json'; CopyNew $compiledSource $compiledCopy
  $aclCopy=Join-Path $EvidenceDir 'acl-promotion.json'; CopyNew $aclSource $aclCopy
  $checkpointBaselineCopy=Join-Path $EvidenceDir 'checkpoint-source-baseline.json'; CopyNew $checkpointBaselineSource $checkpointBaselineCopy
  $sourceProvCopy=Join-Path $EvidenceDir 'build-source-provenance.json'; CopyNew $sourceProv $sourceProvCopy
  $preflightCopy=Join-Path $EvidenceDir 'native-build-preflight.json'; CopyNew $preflightSource $preflightCopy
  $auditCopy=Join-Path $EvidenceDir 'cargo-audit.json'; CopyNew $auditSource $auditCopy
  $auditStderrCopy=Join-Path $EvidenceDir 'cargo-audit.stderr.txt'; CopyNew $auditStderrSource $auditStderrCopy
  $nativeRustAuditCopy=Join-Path $EvidenceDir 'cargo-audit-native-rust.json'; CopyNew $nativeRustAuditSource $nativeRustAuditCopy
  $nativeRustAuditStderrCopy=Join-Path $EvidenceDir 'cargo-audit-native-rust.stderr.txt'; CopyNew $nativeRustAuditStderrSource $nativeRustAuditStderrCopy
  if((Sha256 $candidateCopy) -ne (Sha256 $CandidateBuild)){ throw 'Candidate-build copy changed during final-root assembly.' }
  if((Sha256 $compiledCopy) -ne [string]$candidate.compiledCommandSmokeEvidenceSha256){ throw 'Compiled-smoke copy changed during final-root assembly.' }
  if((Sha256 $aclCopy) -ne [string]$candidate.aclPromotionEvidenceSha256){ throw 'ACL-promotion copy changed during final-root assembly.' }
  if((Sha256 $checkpointBaselineCopy) -ne [string]$candidate.checkpointSourceBaselineEvidenceSha256){ throw 'Checkpoint-source-baseline copy changed during final-root assembly.' }
  if((Sha256 $sourceProvCopy) -ne [string]$candidate.sourceProvenanceEvidenceSha256){ throw 'Source-provenance copy changed during final-root assembly.' }
  if((Sha256 $preflightCopy) -ne [string]$candidate.nativeBuildPreflightEvidenceSha256){ throw 'Native-preflight copy changed during final-root assembly.' }
  if((Sha256 $auditCopy) -ne [string]$candidate.cargoAuditEvidenceSha256){ throw 'Cargo-audit copy changed during final-root assembly.' }
  if((Sha256 $auditStderrCopy) -ne [string]$candidate.cargoAuditStderrSha256){ throw 'Cargo-audit stderr copy changed during final-root assembly.' }
  if((Sha256 $nativeRustAuditCopy) -ne [string]$candidate.nativeRustCargoAuditEvidenceSha256){ throw 'Native-rust cargo-audit copy changed during final-root assembly.' }
  if((Sha256 $nativeRustAuditStderrCopy) -ne [string]$candidate.nativeRustCargoAuditStderrSha256){ throw 'Native-rust cargo-audit stderr copy changed during final-root assembly.' }

  $exeCopy=Join-Path $ArtifactDir 'borion-finance.exe'; CopyNew $SignedExe $exeCopy
  $installerCopy=Join-Path $ArtifactDir 'borion-finance-setup.exe'; CopyNew $SignedInstaller $installerCopy
  function Artifact([string]$p){
    $i=Get-Item -LiteralPath $p; $h=Get-FileHash -Algorithm SHA256 -LiteralPath $p; $sig=RequireValidSignature $p; $pe=PeIdentity $p
    [ordered]@{path=$i.FullName;size=$i.Length;sha256=$h.Hash.ToLowerInvariant();unsignedContentSha256=$pe.unsignedContentSha256;signatureStatus=[string]$sig.Status;signer=$sig.SignerCertificate.Subject;certificateThumbprint=$sig.SignerCertificate.Thumbprint;signerNotBeforeUtc=$sig.SignerCertificate.NotBefore.ToUniversalTime().ToString('o');signerNotAfterUtc=$sig.SignerCertificate.NotAfter.ToUniversalTime().ToString('o');timestampSigner=$sig.TimeStamperCertificate.Subject;timestampCertificateThumbprint=$sig.TimeStamperCertificate.Thumbprint;timestampNotBeforeUtc=$sig.TimeStamperCertificate.NotBefore.ToUniversalTime().ToString('o');timestampNotAfterUtc=$sig.TimeStamperCertificate.NotAfter.ToUniversalTime().ToString('o')}
  }
  $exeRecord=Artifact $exeCopy; $installerRecord=Artifact $installerCopy
  if($exeRecord.certificateThumbprint -ne $installerRecord.certificateThumbprint){ throw 'Copied signed artifacts no longer share one signing certificate.' }
  $report=[ordered]@{
    evidenceVersion=3; candidateRunId=[string]$candidate.candidateRunId; status='signed-candidate-not-release'; sealedAtUtc=(Get-Date).ToUniversalTime().ToString('o')
    sourceCandidateBuildEvidencePath=$candidateCopy
    sourceCandidateBuildEvidenceSha256=(Sha256 $candidateCopy)
    finalRootAssembled=$true
    candidateIdentityMatched=$true
    sameSignerCertificate=$true
    trustedTimestampPresent=$true
    signerCertificateThumbprint=$exeRecord.certificateThumbprint
    cargoLockSha256=$candidate.cargoLockSha256
    nativeRustCargoLockSha256=$candidate.nativeRustCargoLockSha256
    compiledCommandSmokeEvidence=$compiledCopy
    compiledCommandSmokeEvidenceSha256=$candidate.compiledCommandSmokeEvidenceSha256
    aclPromotionEvidence=$aclCopy
    aclPromotionEvidenceSha256=$candidate.aclPromotionEvidenceSha256
    checkpointSourceBaselineEvidence=$checkpointBaselineCopy
    checkpointSourceBaselineEvidenceSha256=$candidate.checkpointSourceBaselineEvidenceSha256
    sourceProvenanceEvidence=$sourceProvCopy
    sourceProvenanceEvidenceSha256=$candidate.sourceProvenanceEvidenceSha256
    nativeBuildPreflightEvidence=$preflightCopy
    nativeBuildPreflightEvidenceSha256=$candidate.nativeBuildPreflightEvidenceSha256
    cargoAuditEvidence=$auditCopy
    cargoAuditEvidenceSha256=$candidate.cargoAuditEvidenceSha256
    cargoAuditStderrEvidence=$auditStderrCopy
    cargoAuditStderrSha256=$candidate.cargoAuditStderrSha256
    nativeRustCargoAuditEvidence=$nativeRustAuditCopy
    nativeRustCargoAuditEvidenceSha256=$candidate.nativeRustCargoAuditEvidenceSha256
    nativeRustCargoAuditStderrEvidence=$nativeRustAuditStderrCopy
    nativeRustCargoAuditStderrSha256=$candidate.nativeRustCargoAuditStderrSha256
    cargoAuditVersion=$candidate.cargoAuditVersion
    toolchainVersions=$candidate.toolchainVersions
    toolchainExecutables=$candidate.toolchainExecutables
    releaseEnvironmentPolicy=$candidate.releaseEnvironmentPolicy
    pythonInterpreter=$candidate.pythonInterpreter
    exe=$exeRecord; installer=$installerRecord
    rule='Immutable signed copies plus exact candidate/smoke/ACL provenance are assembled into one final evidence root. This report alone is not release approval.'
  }
  WriteNewUtf8 (Join-Path $EvidenceDir 'signed-candidate.json') (($report | ConvertTo-Json -Depth 8) + [Environment]::NewLine)
} catch {
  if($created -and (Test-Path -LiteralPath $EvidenceDir)){ Remove-Item -LiteralPath $EvidenceDir -Recurse -Force -ErrorAction SilentlyContinue }
  throw
}
Assert-CandidatePythonIdentity 'signed-candidate completion'
Write-Host "Signed candidate and provenance assembled in final evidence root $EvidenceDir"
