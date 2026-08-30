#!/usr/bin/env python3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
files=list((ROOT/'native-rust/src').glob('*.rs'))+list((ROOT/'native-tauri/src').glob('*.rs'))
violations=[]
for p in files:
    text=p.read_text(encoding='utf-8')
    prod=text.split('#[cfg(test)]',1)[0]
    for token in ('.unwrap()', '.expect(', 'panic!('):
        if token in prod:
            violations.append(f'{p.relative_to(ROOT)}:{token}')
if violations:
    raise SystemExit('FAIL — production Rust panic surface remains: '+', '.join(violations))
for rel in ('tools/native_rust_templates/archive.rs','tools/native_rust_templates/sha256.rs'):
    text=(ROOT/rel).read_text(encoding='utf-8')
    for token in ('.unwrap()', '.expect(', 'panic!('):
        if token in text: raise SystemExit(f'FAIL — generator template can reintroduce {token}: {rel}')
print('OK — V36 panic-free Rust core: native-rust + native-tauri production paths and core templates contain no unwrap(), expect() or panic!().')
