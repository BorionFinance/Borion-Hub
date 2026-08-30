use std::collections::BTreeMap;

pub const MAX_JSON_DEPTH: usize = 128;

#[derive(Debug, Clone, PartialEq)]
pub enum JsonValue {
    Null,
    Bool(bool),
    Number(String),
    String(String),
    Array(Vec<JsonValue>),
    Object(BTreeMap<String, JsonValue>),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum JsonError {
    InvalidUtf8,
    UnexpectedEnd,
    UnexpectedToken(usize),
    TrailingData(usize),
    DuplicateKey(String),
    InvalidEscape(usize),
    InvalidUnicode(usize),
    InvalidNumber(usize),
    NonFiniteNumber(usize),
    MaximumDepthExceeded,
    ExpectedObject,
    ExpectedArray,
}

impl JsonValue {
    pub fn as_object(&self) -> Option<&BTreeMap<String, JsonValue>> {
        match self { Self::Object(v) => Some(v), _ => None }
    }
    pub fn as_object_mut(&mut self) -> Option<&mut BTreeMap<String, JsonValue>> {
        match self { Self::Object(v) => Some(v), _ => None }
    }
    pub fn as_array(&self) -> Option<&[JsonValue]> {
        match self { Self::Array(v) => Some(v), _ => None }
    }
    pub fn as_array_mut(&mut self) -> Option<&mut Vec<JsonValue>> {
        match self { Self::Array(v) => Some(v), _ => None }
    }
    pub fn as_str(&self) -> Option<&str> {
        match self { Self::String(v) => Some(v), _ => None }
    }
    pub fn as_bool(&self) -> Option<bool> {
        match self { Self::Bool(v) => Some(*v), _ => None }
    }
    pub fn as_u64_exact(&self) -> Option<u64> {
        let Self::Number(raw) = self else { return None; };
        if raw.starts_with('-') || raw.contains('.') || raw.contains('e') || raw.contains('E') { return None; }
        raw.parse().ok()
    }
    pub fn get(&self, key: &str) -> Option<&JsonValue> {
        self.as_object()?.get(key)
    }
    pub fn get_mut(&mut self, key: &str) -> Option<&mut JsonValue> {
        self.as_object_mut()?.get_mut(key)
    }
    pub fn stringish(&self) -> Option<String> {
        match self {
            Self::String(v) => Some(v.clone()),
            Self::Number(v) => Some(v.clone()),
            Self::Bool(v) => Some(if *v { "true" } else { "false" }.to_owned()),
            _ => None,
        }
    }
}

pub fn object(entries: impl IntoIterator<Item = (String, JsonValue)>) -> JsonValue {
    JsonValue::Object(entries.into_iter().collect())
}

pub fn string(value: impl Into<String>) -> JsonValue { JsonValue::String(value.into()) }
pub fn number_u64(value: u64) -> JsonValue { JsonValue::Number(value.to_string()) }
pub fn number_i64(value: i64) -> JsonValue { JsonValue::Number(value.to_string()) }

pub fn parse_json_bytes(bytes: &[u8]) -> Result<JsonValue, JsonError> {
    let text = std::str::from_utf8(bytes).map_err(|_| JsonError::InvalidUtf8)?;
    parse_json(text)
}

pub fn parse_json(text: &str) -> Result<JsonValue, JsonError> {
    let mut p = Parser { input: text.as_bytes(), pos: 0 };
    p.skip_ws();
    let value = p.parse_value(0)?;
    p.skip_ws();
    if p.pos != p.input.len() { return Err(JsonError::TrailingData(p.pos)); }
    Ok(value)
}

struct Parser<'a> { input: &'a [u8], pos: usize }

impl<'a> Parser<'a> {
    fn peek(&self) -> Option<u8> { self.input.get(self.pos).copied() }
    fn bump(&mut self) -> Option<u8> { let b = self.peek()?; self.pos += 1; Some(b) }
    fn skip_ws(&mut self) { while matches!(self.peek(), Some(b' ' | b'\n' | b'\r' | b'\t')) { self.pos += 1; } }
    fn expect_bytes(&mut self, tail: &[u8]) -> Result<(), JsonError> {
        if self.input.get(self.pos..self.pos + tail.len()) == Some(tail) { self.pos += tail.len(); Ok(()) }
        else { Err(JsonError::UnexpectedToken(self.pos)) }
    }
    fn parse_value(&mut self, depth: usize) -> Result<JsonValue, JsonError> {
        if depth > MAX_JSON_DEPTH { return Err(JsonError::MaximumDepthExceeded); }
        self.skip_ws();
        match self.peek().ok_or(JsonError::UnexpectedEnd)? {
            b'n' => { self.expect_bytes(b"null")?; Ok(JsonValue::Null) }
            b't' => { self.expect_bytes(b"true")?; Ok(JsonValue::Bool(true)) }
            b'f' => { self.expect_bytes(b"false")?; Ok(JsonValue::Bool(false)) }
            b'"' => Ok(JsonValue::String(self.parse_string()?)),
            b'[' => self.parse_array(depth + 1),
            b'{' => self.parse_object(depth + 1),
            b'-' | b'0'..=b'9' => self.parse_number(),
            _ => Err(JsonError::UnexpectedToken(self.pos)),
        }
    }
    fn parse_array(&mut self, depth: usize) -> Result<JsonValue, JsonError> {
        self.pos += 1;
        self.skip_ws();
        let mut values = Vec::new();
        if self.peek() == Some(b']') { self.pos += 1; return Ok(JsonValue::Array(values)); }
        loop {
            values.push(self.parse_value(depth)?);
            self.skip_ws();
            match self.bump().ok_or(JsonError::UnexpectedEnd)? {
                b',' => { self.skip_ws(); }
                b']' => break,
                _ => return Err(JsonError::UnexpectedToken(self.pos.saturating_sub(1))),
            }
        }
        Ok(JsonValue::Array(values))
    }
    fn parse_object(&mut self, depth: usize) -> Result<JsonValue, JsonError> {
        self.pos += 1;
        self.skip_ws();
        let mut values = BTreeMap::new();
        if self.peek() == Some(b'}') { self.pos += 1; return Ok(JsonValue::Object(values)); }
        loop {
            if self.peek() != Some(b'"') { return Err(JsonError::UnexpectedToken(self.pos)); }
            let key = self.parse_string()?;
            if values.contains_key(&key) { return Err(JsonError::DuplicateKey(key)); }
            self.skip_ws();
            if self.bump() != Some(b':') { return Err(JsonError::UnexpectedToken(self.pos.saturating_sub(1))); }
            self.skip_ws();
            let value = self.parse_value(depth)?;
            values.insert(key, value);
            self.skip_ws();
            match self.bump().ok_or(JsonError::UnexpectedEnd)? {
                b',' => { self.skip_ws(); }
                b'}' => break,
                _ => return Err(JsonError::UnexpectedToken(self.pos.saturating_sub(1))),
            }
        }
        Ok(JsonValue::Object(values))
    }
    fn parse_hex4(&mut self) -> Result<u16, JsonError> {
        let start = self.pos;
        let mut value = 0u16;
        for _ in 0..4 {
            let b = self.bump().ok_or(JsonError::UnexpectedEnd)?;
            let digit = match b {
                b'0'..=b'9' => (b - b'0') as u16,
                b'a'..=b'f' => (b - b'a' + 10) as u16,
                b'A'..=b'F' => (b - b'A' + 10) as u16,
                _ => return Err(JsonError::InvalidUnicode(start)),
            };
            value = (value << 4) | digit;
        }
        Ok(value)
    }
    fn parse_string(&mut self) -> Result<String, JsonError> {
        if self.bump() != Some(b'"') { return Err(JsonError::UnexpectedToken(self.pos)); }
        let mut out = String::new();
        let mut plain_start = self.pos;
        loop {
            let b = self.peek().ok_or(JsonError::UnexpectedEnd)?;
            match b {
                b'"' => {
                    if plain_start < self.pos {
                        let piece = std::str::from_utf8(&self.input[plain_start..self.pos]).map_err(|_| JsonError::InvalidUtf8)?;
                        out.push_str(piece);
                    }
                    self.pos += 1;
                    return Ok(out);
                }
                b'\\' => {
                    if plain_start < self.pos {
                        let piece = std::str::from_utf8(&self.input[plain_start..self.pos]).map_err(|_| JsonError::InvalidUtf8)?;
                        out.push_str(piece);
                    }
                    self.pos += 1;
                    let esc_pos = self.pos;
                    match self.bump().ok_or(JsonError::UnexpectedEnd)? {
                        b'"' => out.push('"'), b'\\' => out.push('\\'), b'/' => out.push('/'),
                        b'b' => out.push('\u{0008}'), b'f' => out.push('\u{000C}'), b'n' => out.push('\n'), b'r' => out.push('\r'), b't' => out.push('\t'),
                        b'u' => {
                            let high = self.parse_hex4()?;
                            let scalar = if (0xD800..=0xDBFF).contains(&high) {
                                if self.bump() != Some(b'\\') || self.bump() != Some(b'u') { return Err(JsonError::InvalidUnicode(esc_pos)); }
                                let low = self.parse_hex4()?;
                                if !(0xDC00..=0xDFFF).contains(&low) { return Err(JsonError::InvalidUnicode(esc_pos)); }
                                0x10000 + ((((high as u32) - 0xD800) << 10) | ((low as u32) - 0xDC00))
                            } else if (0xDC00..=0xDFFF).contains(&high) {
                                return Err(JsonError::InvalidUnicode(esc_pos));
                            } else { high as u32 };
                            out.push(char::from_u32(scalar).ok_or(JsonError::InvalidUnicode(esc_pos))?);
                        }
                        _ => return Err(JsonError::InvalidEscape(esc_pos)),
                    }
                    plain_start = self.pos;
                }
                0x00..=0x1F => return Err(JsonError::UnexpectedToken(self.pos)),
                _ => self.pos += 1,
            }
        }
    }
    fn parse_number(&mut self) -> Result<JsonValue, JsonError> {
        let start = self.pos;
        if self.peek() == Some(b'-') { self.pos += 1; }
        match self.peek().ok_or(JsonError::UnexpectedEnd)? {
            b'0' => { self.pos += 1; if matches!(self.peek(), Some(b'0'..=b'9')) { return Err(JsonError::InvalidNumber(start)); } }
            b'1'..=b'9' => { self.pos += 1; while matches!(self.peek(), Some(b'0'..=b'9')) { self.pos += 1; } }
            _ => return Err(JsonError::InvalidNumber(start)),
        }
        if self.peek() == Some(b'.') {
            self.pos += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) { return Err(JsonError::InvalidNumber(start)); }
            while matches!(self.peek(), Some(b'0'..=b'9')) { self.pos += 1; }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            self.pos += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) { self.pos += 1; }
            if !matches!(self.peek(), Some(b'0'..=b'9')) { return Err(JsonError::InvalidNumber(start)); }
            while matches!(self.peek(), Some(b'0'..=b'9')) { self.pos += 1; }
        }
        let raw = std::str::from_utf8(&self.input[start..self.pos]).map_err(|_| JsonError::InvalidUtf8)?;
        if raw.contains('.') || raw.contains('e') || raw.contains('E') {
            let parsed = raw.parse::<f64>().map_err(|_| JsonError::InvalidNumber(start))?;
            if !parsed.is_finite() { return Err(JsonError::NonFiniteNumber(start)); }
            return Ok(JsonValue::Number(canonical_float_text(parsed)));
        }
        Ok(JsonValue::Number(raw.to_owned()))
    }
}

/// Python/CPython-compatible finite-float rendering used by the frozen Borion
/// canonical JSON contract. Python's JSON encoder delegates finite floats to
/// `repr(float)`: fixed notation is used for exponents -4..15 and scientific
/// notation outside that range, with a signed exponent padded to at least two
/// digits. Rust's standard float formatting provides the same shortest-roundtrip
/// digits; this function normalizes the notation boundary/exponent spelling.
fn canonical_float_text(value: f64) -> String {
    debug_assert!(value.is_finite());
    if value == 0.0 {
        return if value.is_sign_negative() { "-0.0".to_owned() } else { "0.0".to_owned() };
    }
    let abs = value.abs();
    if abs < 1e-4 || abs >= 1e16 {
        let raw = format!("{value:e}");
        let Some((mantissa, exponent)) = raw.split_once('e') else { return raw; };
        let (negative, digits) = if let Some(rest) = exponent.strip_prefix('-') {
            (true, rest)
        } else if let Some(rest) = exponent.strip_prefix('+') {
            (false, rest)
        } else {
            (false, exponent)
        };
        let digits = digits.trim_start_matches('0');
        let digits = if digits.is_empty() { "0" } else { digits };
        let padded = if digits.len() < 2 { format!("0{digits}") } else { digits.to_owned() };
        return format!("{mantissa}e{}{padded}", if negative { "-" } else { "+" });
    }
    let mut fixed = value.to_string();
    if !fixed.contains('.') && !fixed.contains('e') && !fixed.contains('E') { fixed.push_str(".0"); }
    fixed
}

pub fn number_f64(value: f64) -> Result<JsonValue, JsonError> {
    if !value.is_finite() { return Err(JsonError::NonFiniteNumber(0)); }
    Ok(JsonValue::Number(canonical_float_text(value)))
}

pub fn canonical_json(value: &JsonValue) -> String {
    let mut out = String::new();
    write_canonical(value, &mut out);
    out
}

fn write_canonical(value: &JsonValue, out: &mut String) {
    match value {
        JsonValue::Null => out.push_str("null"),
        JsonValue::Bool(v) => out.push_str(if *v { "true" } else { "false" }),
        JsonValue::Number(v) => out.push_str(v),
        JsonValue::String(v) => write_string(v, out),
        JsonValue::Array(values) => {
            out.push('[');
            for (i, value) in values.iter().enumerate() { if i != 0 { out.push(','); } write_canonical(value, out); }
            out.push(']');
        }
        JsonValue::Object(values) => {
            out.push('{');
            for (i, (key, value)) in values.iter().enumerate() {
                if i != 0 { out.push(','); }
                write_string(key, out); out.push(':'); write_canonical(value, out);
            }
            out.push('}');
        }
    }
}

fn write_string(value: &str, out: &mut String) {
    out.push('"');
    for c in value.chars() {
        match c {
            '"' => out.push_str("\\\""), '\\' => out.push_str("\\\\"), '\u{0008}' => out.push_str("\\b"),
            '\u{000C}' => out.push_str("\\f"), '\n' => out.push_str("\\n"), '\r' => out.push_str("\\r"), '\t' => out.push_str("\\t"),
            c if c <= '\u{001F}' => { use std::fmt::Write; let _ = write!(out, "\\u{:04x}", c as u32); }
            c => out.push(c),
        }
    }
    out.push('"');
}

pub fn canonical_json_is_byte_identical(raw: &str) -> Result<bool, JsonError> {
    Ok(canonical_json(&parse_json(raw)?) == raw)
}
