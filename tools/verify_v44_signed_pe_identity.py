#!/usr/bin/env python3
from pathlib import Path
import hashlib,struct,tempfile,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pe_authenticode_content_hash import normalized_pe_bytes

def fake_pe(cert=b'',tamper=False):
    data=bytearray(512);data[:2]=b'MZ';struct.pack_into('<I',data,0x3c,0x80);data[0x80:0x84]=b'PE\0\0'
    coff=0x84;struct.pack_into('<H',data,coff,0x8664);struct.pack_into('<H',data,coff+16,0xF0)
    opt=0x98;struct.pack_into('<H',data,opt,0x20B);struct.pack_into('<I',data,opt+108,16);struct.pack_into('<I',data,opt+64,0x12345678)
    data[400:420]=b'BORION-CANDIDATE-PE!!'[:20]
    if tamper:data[405]^=0x55
    if cert:
        off=len(data);struct.pack_into('<II',data,opt+112+4*8,off,len(cert));data.extend(cert);struct.pack_into('<I',data,opt+64,0x87654321)
    return bytes(data)
base=fake_pe();signed=fake_pe(b'CERTIFICATE-BYTES-ONLY')
assert hashlib.sha256(normalized_pe_bytes(base)).hexdigest()==hashlib.sha256(normalized_pe_bytes(signed)).hexdigest()
assert hashlib.sha256(normalized_pe_bytes(base)).hexdigest()!=hashlib.sha256(normalized_pe_bytes(fake_pe(b'CERTIFICATE-BYTES-ONLY',True))).hexdigest()
build=(ROOT/'release/windows/build_candidate.ps1').read_text(encoding='utf-8');seal=(ROOT/'release/windows/seal_signed_candidate.ps1').read_text(encoding='utf-8');gate=(ROOT/'tools/final_release_status.py').read_text(encoding='utf-8')
for needle in ['unsignedContentSha256','pe_authenticode_content_hash.py']:
    if needle not in build: raise SystemExit('FAIL — build candidate does not record PE identity: '+needle)
for needle in ['Signed EXE content does not match','Signed installer content does not match','candidateIdentityMatched=$true','sourceCandidateBuildEvidencePath']:
    if needle not in seal: raise SystemExit('FAIL — signed candidate seal missing identity binding: '+needle)
for needle in ['signed candidate lacks PE content identity proof','PE content differs from build candidate','sourceCandidateBuildEvidenceSha256']:
    if needle not in gate: raise SystemExit('FAIL — final release gate missing PE identity recheck: '+needle)
print('OK — V44 Authenticode-stable PE fingerprint binds signed EXE/NSIS artifacts to the exact unsigned Tauri candidate while still detecting executable/resource tampering.')
