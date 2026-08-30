#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from core.borion_core import load_legacy_rar_archive, rar_import_capability, detect_legacy_json_format, sha256_file

def inspect(path:Path, expected:str)->dict:
    if not path.is_file(): raise ValueError(f'{expected} fixture missing: {path}')
    import rarfile
    with rarfile.RarFile(str(path)) as rf:
        infos=[i for i in rf.infolist() if not i.isdir()]
        if not infos: raise ValueError(f'{expected} fixture has no files')
        compressed=[i for i in infos if i.compress_type != rarfile.RAR_M0]
        if not compressed: raise ValueError(f'{expected} fixture is Store-only; a genuinely compressed fixture is required')
        version=getattr(rf,'_file_parser',None)
        sig=path.read_bytes()[:8]
        actual='RAR5' if sig.startswith(b'Rar!\x1a\x07\x01\x00') else ('RAR4' if sig.startswith(b'Rar!\x1a\x07\x00') else 'UNKNOWN')
        if actual != expected: raise ValueError(f'fixture signature is {actual}, expected {expected}')
    payload=load_legacy_rar_archive(path)
    detected=detect_legacy_json_format(payload)
    return {'fixture':expected,'fileSha256':sha256_file(path),'archiveMemberCount':len(infos),'compressedMemberCount':len(compressed),'detectedFormat':detected.get('format'),'detectedVersion':detected.get('version'),'rawFinancialValuesIncluded':False}

def main(argv=None):
    p=argparse.ArgumentParser(description='Fail-closed proof for real compressed RAR4/RAR5 Borion migration fixtures')
    p.add_argument('--rar4',type=Path,required=True);p.add_argument('--rar5',type=Path,required=True);p.add_argument('--report',type=Path)
    a=p.parse_args(argv);cap=rar_import_capability()
    if not cap.get('compressedAvailable'):
        print('FAIL — no compressed-RAR backend is available: '+str(cap.get('reason')),file=sys.stderr);return 2
    try: results=[inspect(a.rar4.resolve(),'RAR4'),inspect(a.rar5.resolve(),'RAR5')]
    except Exception as e: print(f'FAIL — compressed RAR evidence failed: {type(e).__name__}: {e}',file=sys.stderr);return 1
    report={'ok':True,'reportVersion':1,'backend':cap.get('backend'),'libarchive':cap.get('libarchive'),'fixtures':results,'privacy':{'rawPayloadIncluded':False,'rawFinancialValuesIncluded':False}}
    text=json.dumps(report,ensure_ascii=False,indent=2,sort_keys=True)+'\n'
    if a.report:a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(text,encoding='utf-8')
    print(text,end='');return 0
if __name__=='__main__':raise SystemExit(main())
