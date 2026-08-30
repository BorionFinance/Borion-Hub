#!/usr/bin/env python3
"""Compute a PE content fingerprint stable across Authenticode signing.

The normalized hash zeros the PE checksum and security-directory entry and removes
only the WIN_CERTIFICATE table bytes. Any executable/code/resource change still
changes the fingerprint. This is an evidence-binding helper, not a signature
validator; Windows Authenticode validation remains mandatory separately.
"""
from __future__ import annotations
import argparse, hashlib, json, struct
from pathlib import Path

class PEError(ValueError): pass

def _u16(b:bytes,o:int)->int:
    if o<0 or o+2>len(b): raise PEError('truncated u16')
    return struct.unpack_from('<H',b,o)[0]
def _u32(b:bytes,o:int)->int:
    if o<0 or o+4>len(b): raise PEError('truncated u32')
    return struct.unpack_from('<I',b,o)[0]

def normalized_pe_bytes(data:bytes)->bytes:
    if len(data)<0x40 or data[:2]!=b'MZ': raise PEError('missing DOS MZ header')
    pe=_u32(data,0x3c)
    if pe<0x40 or pe+24>len(data) or data[pe:pe+4]!=b'PE\0\0': raise PEError('invalid PE signature/offset')
    coff=pe+4; opt=pe+24; opt_size=_u16(data,coff+16)
    if opt_size<96 or opt+opt_size>len(data): raise PEError('truncated PE optional header')
    magic=_u16(data,opt)
    if magic==0x10B: num_rva_off=opt+92; data_dir_off=opt+96
    elif magic==0x20B: num_rva_off=opt+108; data_dir_off=opt+112
    else: raise PEError(f'unsupported optional-header magic 0x{magic:04x}')
    checksum_off=opt+64
    if checksum_off+4>opt+opt_size: raise PEError('optional header missing checksum')
    num_dirs=_u32(data,num_rva_off)
    security_off=security_size=0
    sec_dir_entry=None
    if num_dirs>4:
        sec_dir_entry=data_dir_off+4*8
        if sec_dir_entry+8>opt+opt_size: raise PEError('security directory entry outside optional header')
        security_off=_u32(data,sec_dir_entry); security_size=_u32(data,sec_dir_entry+4)
        if (security_off==0)!=(security_size==0): raise PEError('partial security directory pointer')
        if security_size:
            end=security_off+security_size
            if security_off<len(data) and end<=len(data): pass
            else: raise PEError('certificate table outside file')
    out=bytearray(data)
    out[checksum_off:checksum_off+4]=b'\0'*4
    if sec_dir_entry is not None: out[sec_dir_entry:sec_dir_entry+8]=b'\0'*8
    if security_size: del out[security_off:security_off+security_size]
    return bytes(out)

def evidence(path:Path)->dict:
    raw=path.read_bytes(); normalized=normalized_pe_bytes(raw)
    return {'path':str(path.resolve()),'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'unsignedContentSha256':hashlib.sha256(normalized).hexdigest()}

def main()->int:
    ap=argparse.ArgumentParser();ap.add_argument('path',type=Path);ap.add_argument('--json',action='store_true');a=ap.parse_args()
    try:r=evidence(a.path)
    except (OSError,PEError) as e:
        print(f'FAIL — PE identity fingerprint: {e}');return 2
    print(json.dumps(r,ensure_ascii=False,separators=(',',':')) if a.json else r['unsignedContentSha256'])
    return 0
if __name__=='__main__': raise SystemExit(main())
