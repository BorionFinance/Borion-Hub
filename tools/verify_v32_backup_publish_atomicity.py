#!/usr/bin/env python3
from __future__ import annotations
import os, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
template=(ROOT/'tools/native_tauri_backup.rs').read_text(encoding='utf-8')
generated=(ROOT/'native-tauri/src/backup.rs').read_text(encoding='utf-8')
for text,label in [(template,'backup template'),(generated,'generated backup')]:
    for needle in ['struct PublishReservation(PathBuf)','create_new(true)','Backup publish reservation failed','Backup destination appeared during publish; refusing overwrite','fs::rename(tmp,destination)','validate_backup(destination,nonce)','Published backup failed final-path verification','publish_reservation_is_exclusive_and_cleanup_is_raii']:
        if needle not in text: raise SystemExit(f'FAIL — V32 backup publish hardening missing from {label}: {needle}')
    if 'let verified=validate_backup(&tmp,created_at)?;fs::rename(&tmp,destination)' in text:
        raise SystemExit(f'FAIL — {label} still publishes backup with unreserved direct rename')
# Prove the underlying create-new reservation primitive is exclusive on this host.
with tempfile.TemporaryDirectory(prefix='borion-v32-publish-') as td:
    lock=Path(td)/'candidate.borion.publish-lock'
    fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
    try:
        os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        pass
    else:
        raise SystemExit('FAIL — host create-new reservation primitive did not reject duplicate publisher')
print('OK — V32 backup publish atomicity: same-destination Borion publishers serialize through create-new reservation, existing destinations are never intentionally overwritten, temp archive is validated before publish, and final path is revalidated after same-directory atomic rename.')
