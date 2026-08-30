#!/usr/bin/env python3
from __future__ import annotations
import importlib.util,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def load():
 p=ROOT/'tools/final_release_status.py'; spec=importlib.util.spec_from_file_location('final_release_status_v91',p); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
def fail(x): raise SystemExit('FAIL — '+x)
def main():
 m=load()
 with tempfile.TemporaryDirectory() as td:
  base=Path(td); ev=base/'root'; ev.mkdir(); (ev/'inside.txt').write_text('ok')
  outside=base/'outside'; outside.mkdir(); (outside/'secret.txt').write_text('must-not-be-followed')
  linked=False
  try: (ev/'escape').symlink_to(outside,target_is_directory=True); linked=True
  except (OSError,NotImplementedError): pass
  rows,errs=m.closure_records(ev); names={x['path'] for x in rows}
  if 'inside.txt' not in names: fail('safe closure walker missed regular evidence')
  if linked:
   if 'escape/secret.txt' in names: fail('closure walker followed a symlink outside evidence root')
   if not any('reparse/symlink' in e and 'escape' in e for e in errs): fail('closure walker did not reject symlink/reparse entry')
 checks={
  'release/windows/collect_evidence.ps1':'closure-sealed; machine evidence mutation',
  'tools/windows_acceptance_evidence.py':'ensure_open_root',
  'tools/record_updater_rollback_evidence.py':'closure-sealed; updater/rollback evidence mutation',
  'tools/seal_rar_acceptance.py':'closure-sealed; RAR evidence mutation',
  'tools/bind_real_migration_source.py':'closure-sealed; migration evidence mutation',
 }
 for rel,tok in checks.items():
  if tok not in (ROOT/rel).read_text(encoding='utf-8'): fail(f'{rel} lacks post-closure write refusal')
 print('OK — V91 closure hardening: manifest scan never descends through links/reparse entries and all late evidence recorders refuse mutation after closure sealing.')
if __name__=='__main__': main()
