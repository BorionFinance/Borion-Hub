param(
  [Parameter(Mandatory=$true)][string]$AppExe,
  [Parameter(Mandatory=$true)][string]$Installer,
  [string]$Database,
  [Parameter(Mandatory=$true)][string]$EvidenceDir
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $EvidenceDir -PathType Container)) { throw 'EvidenceDir must already be the sealed final evidence root.' }
$EvidenceDir=(Resolve-Path -LiteralPath $EvidenceDir).Path
if(Test-Path -LiteralPath (Join-Path $EvidenceDir 'release-evidence-manifest.json') -PathType Leaf){ throw 'Final evidence root is already closure-sealed; machine evidence mutation is forbidden.' }
$signedPath=Join-Path $EvidenceDir 'signed-candidate.json'
if(-not (Test-Path -LiteralPath $signedPath -PathType Leaf)){ throw 'Final-root signed-candidate.json is required before machine evidence collection.' }
$expectedApp=[System.IO.Path]::GetFullPath((Join-Path $EvidenceDir 'artifacts\borion-finance.exe'))
$expectedInstaller=[System.IO.Path]::GetFullPath((Join-Path $EvidenceDir 'artifacts\borion-finance-setup.exe'))
$appFull=[System.IO.Path]::GetFullPath($AppExe); $installerFull=[System.IO.Path]::GetFullPath($Installer)
if($appFull -ne $expectedApp){ throw 'AppExe must be the exact final-root artifacts\borion-finance.exe.' }
if($installerFull -ne $expectedInstaller){ throw 'Installer must be the exact final-root artifacts\borion-finance-setup.exe.' }
$machineOut=Join-Path $EvidenceDir 'machine-build-evidence.json'
$computerOut=Join-Path $EvidenceDir 'computer-info.txt'
foreach($p in @($machineOut,$computerOut)){ if(Test-Path -LiteralPath $p){ throw "Machine evidence output already exists; refusing overwrite: $p" } }

function Sha256([string]$p){ return (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLowerInvariant() }
function WriteNewUtf8([string]$PathValue,[string]$TextValue) {
  $stream=[System.IO.File]::Open($PathValue,[System.IO.FileMode]::CreateNew,[System.IO.FileAccess]::Write,[System.IO.FileShare]::None)
  try {
    $writer=New-Object System.IO.StreamWriter($stream,(New-Object System.Text.UTF8Encoding($false)))
    try { $writer.Write($TextValue); $writer.Flush(); $stream.Flush($true) } finally { $writer.Dispose() }
  } finally { $stream.Dispose() }
}
function FileEvidence([string]$PathValue) {
  if (-not $PathValue -or -not (Test-Path -LiteralPath $PathValue -PathType Leaf)) { return $null }
  $item=Get-Item -LiteralPath $PathValue; $sig=Get-AuthenticodeSignature -LiteralPath $PathValue
  return [ordered]@{path=$item.FullName;size=$item.Length;sha256=(Sha256 $item.FullName);signatureStatus=[string]$sig.Status;signer=if($sig.SignerCertificate){$sig.SignerCertificate.Subject}else{$null};certificateThumbprint=if($sig.SignerCertificate){$sig.SignerCertificate.Thumbprint}else{$null};timestampCertificateThumbprint=if($sig.TimeStamperCertificate){$sig.TimeStamperCertificate.Thumbprint}else{$null};timestampSigner=if($sig.TimeStamperCertificate){$sig.TimeStamperCertificate.Subject}else{$null}}
}

$signed=Get-Content -Raw -LiteralPath $signedPath | ConvertFrom-Json
if($signed.evidenceVersion -ne 3 -or [string]$signed.status -ne 'signed-candidate-not-release' -or -not $signed.candidateRunId){ throw 'Signed candidate evidence is not V69+ run-bound evidence.' }
$createdComputer=$false
try {
  WriteNewUtf8 $computerOut ((Get-ComputerInfo | Out-String -Width 4096)); $createdComputer=$true
  $appEvidence=FileEvidence $appFull; $installerEvidence=FileEvidence $installerFull
  if(-not $appEvidence -or -not $installerEvidence){ throw 'Final-root app/installer artifacts are missing.' }
  if($appEvidence.sha256 -ne [string]$signed.exe.sha256 -or $installerEvidence.sha256 -ne [string]$signed.installer.sha256){ throw 'Machine evidence artifacts differ from signed-candidate hashes.' }
  if($appEvidence.signatureStatus -ne 'Valid' -or $installerEvidence.signatureStatus -ne 'Valid'){ throw 'Machine evidence requires Valid Authenticode signatures.' }
  if(-not $appEvidence.timestampCertificateThumbprint -or -not $installerEvidence.timestampCertificateThumbprint){ throw 'Machine evidence requires trusted Authenticode timestamps.' }
  if($appEvidence.certificateThumbprint -ne [string]$signed.exe.certificateThumbprint -or $installerEvidence.certificateThumbprint -ne [string]$signed.installer.certificateThumbprint){ throw 'Machine evidence signer identity differs from signed candidate.' }
  if($appEvidence.timestampCertificateThumbprint -ne [string]$signed.exe.timestampCertificateThumbprint -or $installerEvidence.timestampCertificateThumbprint -ne [string]$signed.installer.timestampCertificateThumbprint){ throw 'Machine evidence timestamp identity differs from signed candidate.' }
  $os=Get-CimInstance Win32_OperatingSystem; $computer=Get-CimInstance Win32_ComputerSystem; $cpu=Get-CimInstance Win32_Processor | Select-Object -First 1
  $computerItem=Get-Item -LiteralPath $computerOut
  $evidence=[ordered]@{
    evidenceVersion=3; candidateRunId=[string]$signed.candidateRunId; signedCandidateEvidenceSha256=(Sha256 $signedPath); collectedAtUtc=(Get-Date).ToUniversalTime().ToString('o')
    machine=[ordered]@{osCaption=$os.Caption;osVersion=$os.Version;osBuild=$os.BuildNumber;architecture=$os.OSArchitecture;manufacturer=$computer.Manufacturer;model=$computer.Model;totalPhysicalMemory=$computer.TotalPhysicalMemory;cpu=$cpu.Name}
    app=$appEvidence; installer=$installerEvidence; database=FileEvidence $Database; powershell=$PSVersionTable.PSVersion.ToString()
    computerInfo=[ordered]@{path=$computerItem.FullName;size=$computerItem.Length;sha256=(Sha256 $computerOut)}
    note='Evidence collection only. This file does not mark any WIN-xx acceptance test passed.'
  }
  WriteNewUtf8 $machineOut (($evidence | ConvertTo-Json -Depth 8) + [Environment]::NewLine)
} catch {
  if(Test-Path -LiteralPath $machineOut){ Remove-Item -LiteralPath $machineOut -Force -ErrorAction SilentlyContinue }
  if($createdComputer -and (Test-Path -LiteralPath $computerOut)){ Remove-Item -LiteralPath $computerOut -Force -ErrorAction SilentlyContinue }
  throw
}
Write-Host "Evidence written to $EvidenceDir"
