//! Experimental exp12-packed@1 adapter. The production grammar is unchanged.
//! Expansion preserves token boundaries and delegates typing and verification.
use crate::{Error, Exp07, Frontend, Limits, Result};
use axl::VerifiedModule;

pub const VERSION: &str = "exp12-packed@1";

fn fail(code: &'static str, message: &'static str) -> Error {
    Error::new("packed", code, None, message)
}

fn alias(name: u8) -> bool {
    matches!(name, b'f' | b'g' | b'h' | b'j')
}

fn local(name: u8) -> bool {
    name.is_ascii_lowercase() && !alias(name) && name != b'p'
}

/// Produce a bounded exp07 source document. Its spans refer to this expanded
/// document, not the compact input. This adapter does not guess token splits.
pub fn expand(source: &[u8], limits: Limits) -> Result<String> {
    if source.len() > limits.source_bytes {
        return Err(fail("F_SOURCE_BYTES", "Packed source exceeds byte limit"));
    }
    let source = std::str::from_utf8(source)
        .map_err(|_| fail("L_UTF8", "Packed source is not UTF-8"))?;
    let mut output = String::new();
    let mut tokens = 0usize;
    for line in source.lines() {
        let line = line.trim_ascii();
        if line.is_empty() {
            continue;
        }
        let mut body = line;
        let bytes = line.as_bytes();
        if bytes.len() >= 3
            && alias(bytes[0])
            && bytes[1] == b'/'
            && bytes[2].is_ascii_digit()
            && let Some((header, rest)) = line.split_once('=')
            && header[2..].bytes().all(|b| b.is_ascii_digit())
        {
            let arity: usize = header[2..]
                .parse()
                .map_err(|_| fail("P_PACKED_HEADER", "Invalid function arity"))?;
            if arity > 5 || arity > limits.parameters {
                return Err(fail("F_PARAMETERS", "Packed arity exceeds limit"));
            }
            if header[2..] != arity.to_string() {
                return Err(fail("P_PACKED_HEADER", "Noncanonical function arity"));
            }
            output.push(bytes[0] as char);
            output.push('(');
            for i in 0..arity {
                if i != 0 {
                    output.push(',');
                }
                output.push((b'a' + i as u8) as char);
            }
            output.push_str(")= ");
            body = rest;
        }
        let b = body.as_bytes();
        let mut i = 0;
        while i < b.len() {
            if b[i].is_ascii_whitespace() {
                i += 1;
                continue;
            }
            let start = i;
            let token = match b[i] {
                b'"' => {
                    i += 1;
                    let mut closed = false;
                    while i < b.len() {
                        match b[i] {
                            b'\\' => {
                                i += 1;
                                if i < b.len() {
                                    i += 1;
                                }
                            }
                            b'"' => {
                                i += 1;
                                closed = true;
                                break;
                            }
                            _ => i += 1,
                        }
                    }
                    if !closed {
                        return Err(fail("L_PACKED_STRING", "Unterminated string"));
                    }
                    &body[start..i]
                }
                b'l' if b.get(i + 1) == Some(&b':') => {
                    let name = *b
                        .get(i + 2)
                        .ok_or_else(|| fail("L_PACKED_TOKEN", "Missing binding name"))?;
                    if !local(name) {
                        return Err(fail("L_PACKED_TOKEN", "Invalid packed binding name"));
                    }
                    i += 3;
                    output.push_str(" let:");
                    output.push(name as char);
                    tokens += 1;
                    if tokens > limits.tokens || output.len() > limits.source_bytes {
                        return Err(fail("F_PACKED_LIMIT", "Expanded source exceeds limits"));
                    }
                    continue;
                }
                b'0'..=b'9' | b'-'
                    if b[i].is_ascii_digit()
                        || b.get(i + 1).is_some_and(u8::is_ascii_digit) =>
                {
                    i += 1;
                    while b.get(i).is_some_and(u8::is_ascii_digit) {
                        i += 1;
                    }
                    &body[start..i]
                }
                b'a'..=b'z' => {
                    i += 1;
                    while b.get(i).is_some_and(u8::is_ascii_lowercase) {
                        i += 1;
                    }
                    let word = &body[start..i];
                    match word {
                        "p" => "print",
                        "true" | "false" | "unit" | "neg" | "not" | "seq" => word,
                        _ if word.len() == 1 && (local(b[start]) || alias(b[start])) => word,
                        _ => return Err(fail("L_PACKED_TOKEN", "Unknown packed word")),
                    }
                }
                b'?' => {
                    i += 1;
                    "if"
                }
                b'+' | b'-' | b'*' | b'/' | b'%' => {
                    i += 1;
                    &body[start..i]
                }
                b'<' | b'>' | b'=' | b'!' | b'&' | b'|' => {
                    let first = b[i];
                    i += 1;
                    let second = if first == b'&' || first == b'|' {
                        first
                    } else {
                        b'='
                    };
                    if b.get(i) == Some(&second) {
                        i += 1;
                    } else if first != b'<' && first != b'>' {
                        return Err(fail("L_PACKED_TOKEN", "Incomplete packed operator"));
                    }
                    &body[start..i]
                }
                _ => return Err(fail("L_PACKED_TOKEN", "Invalid packed token")),
            };
            output.push(' ');
            output.push_str(token);
            tokens += 1;
            if tokens > limits.tokens || output.len() > limits.source_bytes {
                return Err(fail("F_PACKED_LIMIT", "Expanded source exceeds limits"));
            }
        }
        output.push('\n');
        if output.len() > limits.source_bytes {
            return Err(fail("F_SOURCE_BYTES", "Expanded source exceeds byte limit"));
        }
    }
    Ok(output)
}

/// Compile compact source using the existing independently verified pipeline.
/// Downstream diagnostic spans are in the synthetic <packed-expanded> source.
pub fn compile(source: &[u8], limits: Limits) -> Result<VerifiedModule> {
    let expanded = expand(source, limits)?;
    Exp07.compile(expanded.as_bytes(), "<packed-expanded>", limits)
}
