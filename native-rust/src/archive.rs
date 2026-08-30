//! Minimal dependency-free ZIP Store reader/writer for Borion `.borion` archives.
//!
//! Deliberately supports compression method 0 only. This keeps the native backup
//! authority auditable without adding an unverified compression dependency. The
//! Python/oracle validator accepts normal ZIP Store archives.
use std::collections::BTreeSet;
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::Path;
use crate::sha256::Sha256State;

pub const MAX_BORION_ARCHIVE_FILES: usize = 64;
pub const MAX_BORION_UNCOMPRESSED: u64 = 2 * 1024 * 1024 * 1024;
const UTF8_FLAG: u16 = 0x0800;
const LOCAL_SIG:u32=0x04034b50; const CENTRAL_SIG:u32=0x02014b50; const EOCD_SIG:u32=0x06054b50;

#[derive(Debug)] pub enum ArchiveError { Io(String), Invalid(&'static str), InvalidOwned(String), TooLarge }
impl From<io::Error> for ArchiveError { fn from(e:io::Error)->Self{Self::Io(e.to_string())} }

pub enum StoreZipSource<'a> { Bytes(&'a [u8]), File(&'a Path) }
pub struct StoreZipItem<'a> { pub name: &'a str, pub source: StoreZipSource<'a> }
#[derive(Debug,Clone)] pub struct StoreZipEntry { pub name:String, pub crc32:u32, pub size:u64, pub data_offset:u64, pub local_offset:u64 }
#[derive(Debug,Clone)] struct Prepared { name:String, crc32:u32, size:u32, local_offset:u32 }

fn crc32_update(mut crc:u32,data:&[u8])->u32{for &b in data{crc^=b as u32;for _ in 0..8{crc=if crc&1!=0{0xedb88320^(crc>>1)}else{crc>>1};}}crc}
pub fn crc32(data:&[u8])->u32{!crc32_update(!0,data)}
fn safe_name(name:&str)->bool{!name.is_empty()&&!name.starts_with('/')&&!name.starts_with('\\')&&!name.contains('\\')&&!name.split('/').any(|p|p.is_empty()||p=="."||p=="..")}
fn put16<W:Write>(w:&mut W,v:u16)->io::Result<()>{w.write_all(&v.to_le_bytes())} fn put32<W:Write>(w:&mut W,v:u32)->io::Result<()>{w.write_all(&v.to_le_bytes())}
fn get16<R:Read>(r:&mut R)->Result<u16,ArchiveError>{let mut b=[0;2];r.read_exact(&mut b)?;Ok(u16::from_le_bytes(b))} fn get32<R:Read>(r:&mut R)->Result<u32,ArchiveError>{let mut b=[0;4];r.read_exact(&mut b)?;Ok(u32::from_le_bytes(b))}
fn source_meta(source:&StoreZipSource<'_>)->Result<(u32,u32),ArchiveError>{
    match source { StoreZipSource::Bytes(b)=>{let size=u32::try_from(b.len()).map_err(|_|ArchiveError::TooLarge)?;Ok((size,crc32(b)))}, StoreZipSource::File(path)=>{
        let mut f=File::open(path)?;let len=f.metadata()?.len();if len>u32::MAX as u64{return Err(ArchiveError::TooLarge)};let mut crc=!0u32;let mut buf=[0u8;1024*1024];loop{let n=f.read(&mut buf)?;if n==0{break}crc=crc32_update(crc,&buf[..n]);}Ok((len as u32,!crc))
    }}
}
fn copy_source<W:Write>(w:&mut W,source:&StoreZipSource<'_>)->Result<(),ArchiveError>{match source{StoreZipSource::Bytes(b)=>w.write_all(b)?,StoreZipSource::File(path)=>{let mut f=File::open(path)?;io::copy(&mut f,w)?;}}Ok(())}

pub fn write_store_zip(destination:&Path,items:&[StoreZipItem<'_>])->Result<(),ArchiveError>{
    if items.is_empty()||items.len()>MAX_BORION_ARCHIVE_FILES{return Err(ArchiveError::Invalid("invalid ZIP entry count"));}
    let mut names=BTreeSet::new();let mut total=0u64;for item in items{if !safe_name(item.name){return Err(ArchiveError::Invalid("unsafe ZIP member name"));}let folded=item.name.to_ascii_lowercase();if !names.insert(folded){return Err(ArchiveError::Invalid("duplicate ZIP member"));}let(size,_)=source_meta(&item.source)?;total=total.checked_add(size as u64).ok_or(ArchiveError::TooLarge)?;if total>MAX_BORION_UNCOMPRESSED{return Err(ArchiveError::TooLarge)}}
    let mut out=OpenOptions::new().write(true).create_new(true).open(destination)?;let mut prepared=Vec::with_capacity(items.len());
    for item in items{let(size,crc)=source_meta(&item.source)?;let off=u32::try_from(out.stream_position()?).map_err(|_|ArchiveError::TooLarge)?;let name=item.name.as_bytes();let nl=u16::try_from(name.len()).map_err(|_|ArchiveError::TooLarge)?;
        put32(&mut out,LOCAL_SIG)?;put16(&mut out,20)?;put16(&mut out,UTF8_FLAG)?;put16(&mut out,0)?;put16(&mut out,0)?;put16(&mut out,0)?;put32(&mut out,crc)?;put32(&mut out,size)?;put32(&mut out,size)?;put16(&mut out,nl)?;put16(&mut out,0)?;out.write_all(name)?;copy_source(&mut out,&item.source)?;prepared.push(Prepared{name:item.name.to_owned(),crc32:crc,size,local_offset:off});
    }
    let central_offset=u32::try_from(out.stream_position()?).map_err(|_|ArchiveError::TooLarge)?;
    for e in &prepared{let name=e.name.as_bytes();put32(&mut out,CENTRAL_SIG)?;put16(&mut out,20)?;put16(&mut out,20)?;put16(&mut out,UTF8_FLAG)?;put16(&mut out,0)?;put16(&mut out,0)?;put16(&mut out,0)?;put32(&mut out,e.crc32)?;put32(&mut out,e.size)?;put32(&mut out,e.size)?;put16(&mut out,name.len() as u16)?;put16(&mut out,0)?;put16(&mut out,0)?;put16(&mut out,0)?;put16(&mut out,0)?;put32(&mut out,0)?;put32(&mut out,e.local_offset)?;out.write_all(name)?;}
    let central_end=u32::try_from(out.stream_position()?).map_err(|_|ArchiveError::TooLarge)?;let count=prepared.len() as u16;put32(&mut out,EOCD_SIG)?;put16(&mut out,0)?;put16(&mut out,0)?;put16(&mut out,count)?;put16(&mut out,count)?;put32(&mut out,central_end-central_offset)?;put32(&mut out,central_offset)?;put16(&mut out,0)?;out.flush()?;out.sync_all()?;Ok(())
}

fn locate_eocd(f:&mut File,len:u64)->Result<(u64,u16,u32,u32),ArchiveError>{
    let scan_len=len.min(22+65_535);
    f.seek(SeekFrom::End(-(scan_len as i64)))?;
    let mut tail=vec![0u8;scan_len as usize];
    f.read_exact(&mut tail)?;
    let sig=EOCD_SIG.to_le_bytes();
    let mut found=None;
    for i in (0..=tail.len().saturating_sub(22)).rev(){
        if tail[i..i+4]==sig{
            let comment_len=u16::from_le_bytes([tail[i+20],tail[i+21]]) as usize;
            if i+22+comment_len==tail.len(){found=Some(i);break;}
        }
    }
    let index=found.ok_or(ArchiveError::Invalid("ZIP EOCD missing or trailing bytes present"))?;
    let disk=u16::from_le_bytes([tail[index+4],tail[index+5]]);
    let central_disk=u16::from_le_bytes([tail[index+6],tail[index+7]]);
    let disk_entries=u16::from_le_bytes([tail[index+8],tail[index+9]]);
    let total_entries=u16::from_le_bytes([tail[index+10],tail[index+11]]);
    let central_size=u32::from_le_bytes([tail[index+12],tail[index+13],tail[index+14],tail[index+15]]);
    let central_offset=u32::from_le_bytes([tail[index+16],tail[index+17],tail[index+18],tail[index+19]]);
    if disk!=0||central_disk!=0||disk_entries!=total_entries{return Err(ArchiveError::Invalid("multi-disk ZIP is unsupported"));}
    let eocd_pos=len-scan_len+index as u64;
    if u64::from(central_offset)+u64::from(central_size)!=eocd_pos{return Err(ArchiveError::Invalid("ZIP central directory offset/size mismatch"));}
    Ok((eocd_pos,total_entries,central_offset,central_size))
}

pub fn inspect_store_zip(path:&Path)->Result<Vec<StoreZipEntry>,ArchiveError>{
    let mut f=File::open(path)?;
    let len=f.metadata()?.len();
    if len<22{return Err(ArchiveError::Invalid("ZIP too short"));}
    let (_eocd_pos,total_entries,central_offset,_central_size)=locate_eocd(&mut f,len)?;
    if total_entries==0||usize::from(total_entries)>MAX_BORION_ARCHIVE_FILES{return Err(ArchiveError::Invalid("invalid ZIP entry count"));}

    let mut entries=Vec::new();
    let mut names=BTreeSet::new();
    let mut total=0u64;
    f.seek(SeekFrom::Start(0))?;
    while f.stream_position()?<u64::from(central_offset){
        let local_offset=f.stream_position()?;
        let sig=get32(&mut f)?;
        if sig!=LOCAL_SIG{return Err(ArchiveError::InvalidOwned(format!("invalid local ZIP signature at {local_offset}")));}
        let _ver=get16(&mut f)?;
        let flags=get16(&mut f)?;
        let method=get16(&mut f)?;
        let _time=get16(&mut f)?;
        let _date=get16(&mut f)?;
        let crc=get32(&mut f)?;
        let compressed=get32(&mut f)?;
        let size=get32(&mut f)?;
        let nl=get16(&mut f)? as usize;
        let extra=get16(&mut f)? as u64;
        if flags&!UTF8_FLAG!=0{return Err(ArchiveError::Invalid("unsupported ZIP flags"));}
        if method!=0||compressed!=size{return Err(ArchiveError::Invalid("only ZIP Store entries are supported"));}
        let mut nb=vec![0;nl];f.read_exact(&mut nb)?;
        let name=String::from_utf8(nb).map_err(|_|ArchiveError::Invalid("invalid ZIP UTF-8 name"))?;
        if !safe_name(&name){return Err(ArchiveError::Invalid("unsafe ZIP member name"));}
        if !names.insert(name.to_ascii_lowercase()){return Err(ArchiveError::Invalid("duplicate ZIP member"));}
        f.seek(SeekFrom::Current(extra as i64))?;
        let data_offset=f.stream_position()?;
        let end=data_offset.checked_add(size as u64).ok_or(ArchiveError::TooLarge)?;
        if end>u64::from(central_offset){return Err(ArchiveError::Invalid("truncated or overlapping ZIP member"));}
        let mut remain=size as u64;let mut actual=!0u32;let mut buf=[0u8;1024*1024];
        while remain>0{let take=(remain as usize).min(buf.len());f.read_exact(&mut buf[..take])?;actual=crc32_update(actual,&buf[..take]);remain-=take as u64;}
        if !actual!=crc{return Err(ArchiveError::Invalid("ZIP CRC32 mismatch"));}
        total=total.checked_add(size as u64).ok_or(ArchiveError::TooLarge)?;
        if total>MAX_BORION_UNCOMPRESSED{return Err(ArchiveError::TooLarge);}
        entries.push(StoreZipEntry{name,crc32:crc,size:size as u64,data_offset,local_offset});
        if entries.len()>MAX_BORION_ARCHIVE_FILES{return Err(ArchiveError::Invalid("too many ZIP entries"));}
    }
    if f.stream_position()?!=u64::from(central_offset){return Err(ArchiveError::Invalid("ZIP local members do not end at central directory"));}
    if entries.len()!=usize::from(total_entries){return Err(ArchiveError::Invalid("ZIP local/central entry count mismatch"));}

    let mut central_names=BTreeSet::new();
    for expected in &entries{
        if get32(&mut f)?!=CENTRAL_SIG{return Err(ArchiveError::Invalid("invalid central ZIP signature"));}
        let _made=get16(&mut f)?;let _needed=get16(&mut f)?;let flags=get16(&mut f)?;let method=get16(&mut f)?;
        let _time=get16(&mut f)?;let _date=get16(&mut f)?;let crc=get32(&mut f)?;let compressed=get32(&mut f)?;let size=get32(&mut f)?;
        let nl=get16(&mut f)? as usize;let extra=get16(&mut f)? as u64;let comment=get16(&mut f)? as u64;let disk=get16(&mut f)?;
        let _internal=get16(&mut f)?;let _external=get32(&mut f)?;let local_offset=get32(&mut f)? as u64;
        if disk!=0{return Err(ArchiveError::Invalid("multi-disk central ZIP entry"));}
        if flags&!UTF8_FLAG!=0||method!=0||compressed!=size{return Err(ArchiveError::Invalid("central ZIP entry is unsupported"));}
        let mut nb=vec![0;nl];f.read_exact(&mut nb)?;let name=String::from_utf8(nb).map_err(|_|ArchiveError::Invalid("invalid central ZIP UTF-8 name"))?;
        if !safe_name(&name)||!central_names.insert(name.to_ascii_lowercase()){return Err(ArchiveError::Invalid("unsafe or duplicate central ZIP member"));}
        f.seek(SeekFrom::Current((extra+comment) as i64))?;
        if name!=expected.name||crc!=expected.crc32||u64::from(size)!=expected.size||local_offset!=expected.local_offset{
            return Err(ArchiveError::Invalid("ZIP central/local metadata mismatch"));
        }
    }
    let central_end=u64::from(central_offset).checked_add(u64::from(_central_size)).ok_or(ArchiveError::TooLarge)?;
    if f.stream_position()?!=central_end{return Err(ArchiveError::Invalid("ZIP central directory contains unparsed bytes"));}
    Ok(entries)
}

fn find_entry(path:&Path,name:&str)->Result<StoreZipEntry,ArchiveError>{inspect_store_zip(path)?.into_iter().find(|e|e.name==name).ok_or(ArchiveError::Invalid("required ZIP member missing"))}
pub fn read_store_member(path:&Path,name:&str,max:u64)->Result<Vec<u8>,ArchiveError>{let e=find_entry(path,name)?;if e.size>max{return Err(ArchiveError::TooLarge)};let mut f=File::open(path)?;f.seek(SeekFrom::Start(e.data_offset))?;let mut b=vec![0;usize::try_from(e.size).map_err(|_|ArchiveError::TooLarge)?];f.read_exact(&mut b)?;Ok(b)}
pub fn extract_store_member(path:&Path,name:&str,destination:&Path)->Result<(u64,String),ArchiveError>{let e=find_entry(path,name)?;let mut src=File::open(path)?;src.seek(SeekFrom::Start(e.data_offset))?;let mut dst=OpenOptions::new().write(true).create_new(true).open(destination)?;let mut left=e.size;let mut hash=Sha256State::new();let mut buf=[0u8;1024*1024];while left>0{let take=(left as usize).min(buf.len());src.read_exact(&mut buf[..take])?;dst.write_all(&buf[..take])?;hash.update(&buf[..take]);left-=take as u64;}dst.flush()?;dst.sync_all()?;Ok((e.size,hash.finalize_hex()))}
pub fn sha256_file(path:&Path)->Result<(u64,String),ArchiveError>{let mut f=File::open(path)?;let mut h=Sha256State::new();let mut size=0u64;let mut buf=[0u8;1024*1024];loop{let n=f.read(&mut buf)?;if n==0{break}size=size.checked_add(n as u64).ok_or(ArchiveError::TooLarge)?;h.update(&buf[..n]);}Ok((size,h.finalize_hex()))}
