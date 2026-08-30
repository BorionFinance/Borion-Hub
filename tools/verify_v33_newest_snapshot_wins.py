from pathlib import Path
import subprocess
root=Path(__file__).resolve().parents[1]
adapter=(root/'frontend/js/desktop/01-desktop-storage-adapter.js').read_text()
required=[
    "if(!this.pending.has(profileId))",
    "const current=this.dataByProfile.get(String(profileId))",
    "const candidate=current!=null?clone(current):clone(data)",
]
for token in required:
    if token not in adapter:
        raise SystemExit(f'FAIL — V33 newest-snapshot-wins hardening missing: {token}')
subprocess.run(['node','tests/test_desktop_newest_snapshot_wins.mjs'],cwd=root,check=True)
print('OK — V33 newest-snapshot-wins: stale failed writes cannot replace newer pending/cache state.')
