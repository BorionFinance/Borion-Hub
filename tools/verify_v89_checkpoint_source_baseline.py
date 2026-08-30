#!/usr/bin/env python3
from __future__ import annotations
import importlib.util,tempfile,uuid,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def module():
 p=ROOT/'tools/verify_release_source_baseline.py'; spec=importlib.util.spec_from_file_location('release_baseline_v89',p); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
def fail(s): raise SystemExit('FAIL — '+s)
def main():
 m=module()
 with tempfile.TemporaryDirectory() as td:
  out=Path(td)/'baseline.json'; rid=str(uuid.uuid4())
  report=m.build_report(rid) if hasattr(m,'build_report') else None
  if report is None:
   # Exercise CLI-compatible core by creating via module main is intentionally avoided; require helper API.
   fail('baseline verifier lacks build_report helper required for deterministic gate')
  if report.get('ok') is not True or report.get('candidateRunId')!=rid or int(report.get('fileCount') or 0)<=0: fail('approved checkpoint baseline did not verify cleanly')
  if m.verify_report(report): fail('fresh baseline report did not reverify')
  tampered=json.loads(json.dumps(report)); tampered['files'][0]['sha256']='0'*64
  if not m.verify_report(tampered): fail('tampered baseline report was accepted')
 build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8')
 if 'verify_release_source_baseline.py' not in build or 'checkpoint-source-baseline.json' not in build: fail('candidate build does not invoke checkpoint baseline')
 if build.index('verify_release_source_baseline.py')>build.index("$lock = Join-Path $Tauri 'Cargo.lock'"): fail('checkpoint baseline is not verified before lock validation/build mutation')
 seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8'); final=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
 for text,tok in [(seal,'checkpointSourceBaselineEvidenceSha256'),(final,'checkpoint-source-baseline.json'),(final,'_BASE.verify_report(baseline_data)')]:
  if tok not in text: fail('baseline binding missing: '+tok)
 print('OK — V89 checkpoint source baseline: every release-affecting approved file must still match the sealed checkpoint whitelist before lock validation/build; report survives signing and is revalidated final.')
if __name__=='__main__': main()
