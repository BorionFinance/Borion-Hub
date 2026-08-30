#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FREEZE=ROOT/'release/STACK_FREEZE_TEMPLATE.json'
SEMVER=re.compile(r'^\d+\.\d+\.\d+$')
def main()->int:
    ap=argparse.ArgumentParser(description='Record an independently reviewed Tauri CLI freeze; never infer it from the tauri crate version.')
    ap.add_argument('--version',required=True); ap.add_argument('--source-url',required=True); ap.add_argument('--reviewed-at',required=True)
    a=ap.parse_args()
    if not SEMVER.fullmatch(a.version): raise SystemExit('FAIL — --version must be exact x.y.z')
    if not a.source_url.startswith('https://'): raise SystemExit('FAIL — source URL must be HTTPS')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',a.reviewed_at): raise SystemExit('FAIL — --reviewed-at must be YYYY-MM-DD')
    d=json.loads(FREEZE.read_text(encoding='utf-8')); decision=d.setdefault('decision',{})
    decision['tauriCliVersion']=a.version
    decision['tauriCliReview']={'sourceUrl':a.source_url,'reviewedAt':a.reviewed_at,'independentFromRuntimeCrate':True}
    FREEZE.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'OK — frozen cargo-tauri CLI at {a.version}; rerun native_build_preflight.py and review the diff before candidate build.')
    return 0
if __name__=='__main__': raise SystemExit(main())
