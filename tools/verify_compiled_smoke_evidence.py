#!/usr/bin/env python3
from __future__ import annotations
import argparse, hashlib, json, re, uuid
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
MATRIX=ROOT/'release/NATIVE_PORT_MATRIX.json'
SMOKE=re.compile(r'^BORION_COMPILED_SMOKE_PASS:([a-z0-9_]+)\s*$',re.M)
CONTRACT=re.compile(r'^BORION_CONTRACT_V4_PASS:([a-z0-9_]+)\s*$',re.M)
NEGATIVE=re.compile(r'^BORION_NEGATIVE_CONTRACT_V4_PASS:([a-z0-9_-]+)\s*$',re.M)

def expected_commands()->list[str]:
    return [str(x['command']) for x in json.loads(MATRIX.read_text(encoding='utf-8'))['commands']]

def validate_set(label:str,found:list[str],expected:list[str])->list[str]:
    errors=[]
    if len(found)!=len(set(found)): errors.append(f'duplicate {label} marker(s)')
    missing=sorted(set(expected)-set(found)); extra=sorted(set(found)-set(expected))
    if missing: errors.append(f'{label} missing: '+', '.join(missing))
    if extra: errors.append(f'{label} unexpected: '+', '.join(extra))
    if len(found)!=len(expected): errors.append(f'{label} marker count {len(found)} != expected {len(expected)}')
    return errors

def expected_negative_cases()->list[str]:
    vectors=json.loads((ROOT/'port-contract/core-v6-vectors.json').read_text(encoding='utf-8'))
    rows=(vectors.get('commandNegativeTranscript') or {}).get('cases') or []
    names=[str(x.get('name')) for x in rows]
    if len(names)!=20 or len(set(names))!=20:
        raise ValueError('frozen commandNegativeTranscript must contain 20 unique cases')
    return names

def validate(text:str)->tuple[list[str],list[str],list[str],list[str]]:
    expected=expected_commands(); negative_expected=expected_negative_cases(); smoke=SMOKE.findall(text); contract=CONTRACT.findall(text); negative=NEGATIVE.findall(text)
    errors=validate_set('compiled-smoke',smoke,expected)+validate_set('contract-v4',contract,expected)+validate_set('negative-contract-v4',negative,negative_expected)
    return smoke,contract,negative,errors

def main()->int:
    ap=argparse.ArgumentParser(); ap.add_argument('--transcript',required=True); ap.add_argument('--out'); ap.add_argument('--oracle-contract-verified',action='store_true'); ap.add_argument('--candidate-run-id'); ap.add_argument('--cargo-lock-sha256'); ap.add_argument('--native-rust-cargo-lock-sha256'); ap.add_argument('--contract-vector-sha256'); ap.add_argument('--native-matrix-sha256')
    args=ap.parse_args(); p=Path(args.transcript); raw=p.read_bytes(); text=raw.decode('utf-8-sig',errors='replace')
    smoke,contract,negative,errors=validate(text)
    if args.out and not args.oracle_contract_verified:
        errors.append('refusing durable parity evidence without a successful live Python contract-v4 verification in the same pipeline')
    candidate_run_id=None
    if args.out:
        try: candidate_run_id=str(uuid.UUID(str(args.candidate_run_id)))
        except Exception: errors.append('durable compiled evidence requires a valid candidateRunId from the same build pipeline')
    if errors:
        print('FAIL — compiled command/contract evidence')
        for e in errors: print(' -',e)
        return 1
    expected=expected_commands(); contract_count=len(contract) if args.oracle_contract_verified else 0
    report={
      'evidenceVersion':4,
      'candidateRunId':candidate_run_id,
      'status':'compiled-contract-v4-passed-not-full-oracle-equality' if args.oracle_contract_verified else 'transcript-structure-valid-only',
      'generatedAtUtc':datetime.now(timezone.utc).isoformat(),
      'transcriptSha256':hashlib.sha256(raw).hexdigest(),
      'pythonOracleContractV4VerifiedInPipeline':bool(args.oracle_contract_verified),
      'expectedCommandCount':len(expected),
      'compiledSmokePassedCommandCount':len(smoke),
      'contractV4ParityPassedCommandCount':contract_count,
      'negativeContractV4PassedCaseCount':len(negative),
      'negativeContractV4RequiredCaseCount':len(expected_negative_cases()),
      'fullOracleEqualityPassedCommandCount':0,
      'commands':[{'command':c,'compiledSmoke':'passed','contractV4Parity':'passed' if args.oracle_contract_verified else 'not-proven','fullOracleEquality':'not-proven'} for c in expected],
      'provenance':{'cargoLockSha256':args.cargo_lock_sha256,'nativeRustCargoLockSha256':args.native_rust_cargo_lock_sha256,'contractVectorSha256':args.contract_vector_sha256,'nativeMatrixSha256':args.native_matrix_sha256},
      'promotionRule':'Contract-v4 parity evidence can authorize only the narrow custom-command ACL after provenance hashes match; it is not full response equality or release approval.',
    }
    if args.out:
        out=Path(args.out); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(f'OK — compiled transcript: smoke {len(smoke)}/{len(expected)}, contract-v4 {contract_count}/{len(expected)}, negative {len(negative)}/{len(expected_negative_cases())}; full oracle equality remains 0/{len(expected)}.')
    return 0
if __name__=='__main__': raise SystemExit(main())
