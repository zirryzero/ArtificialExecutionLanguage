use crate::{Error, Limits, Result, Span, Syntax};
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Kind {
    Word,
    Number,
    String,
    Symbol,
    Line,
}
#[derive(Clone, Copy)]
pub(super) struct Token {
    pub kind: Kind,
    pub span: Span,
}
impl Token {
    pub fn text(self, source: &str) -> &str {
        &source[self.span.start..self.span.end]
    }
}
pub(super) fn lex(s: &str, limits: Limits, syntax: Syntax) -> Result<Vec<Token>> {
    let bytes = s.as_bytes();
    let mut out = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        let start = i;
        let c = bytes[i];
        i += 1;
        if matches!(c, b' ' | b'\t') {
            continue;
        }
        let err = |code, msg, end| Error::new("lex", code, Some(Span { start, end }), msg);
        if out.len() >= limits.tokens {
            return Err(err("F_TOKENS", "Token limit exceeded", start));
        }
        let kind = match c {
            b'\n' => Kind::Line,
            b'\r' if bytes.get(i) == Some(&b'\n') => {
                i += 1;
                Kind::Line
            }
            b'a'..=b'z' | b'A'..=b'Z' | b'_' => {
                while bytes
                    .get(i)
                    .is_some_and(|b| b.is_ascii_alphanumeric() || *b == b'_')
                {
                    i += 1;
                }
                if i - start > 256 {
                    return Err(err("F_ID_BYTES", "Identifier exceeds 256 bytes", i));
                }
                Kind::Word
            }
            b'0'..=b'9' => {
                while bytes.get(i).is_some_and(u8::is_ascii_digit) {
                    i += 1
                }
                if i - start > 1 && c == b'0' {
                    return Err(err("L_INTEGER", "Leading zero in integer", i));
                }
                Kind::Number
            }
            b'"' => {
                let mut size = 0;
                loop {
                    let Some(&b) = bytes.get(i) else {
                        return Err(err("L_STRING", "Unterminated string", i));
                    };
                    if b == b'"' {
                        i += 1;
                        break;
                    }
                    if b < 32 {
                        return Err(err("L_STRING", "Raw control character in string", i + 1));
                    }
                    if b == b'\\' {
                        i += 1;
                        if !matches!(bytes.get(i), Some(b'"' | b'\\' | b'n' | b'r' | b't')) {
                            return Err(err("L_ESCAPE", "Invalid string escape", i));
                        }
                        i += 1;
                        size += 1;
                    } else {
                        let width = s[i..].chars().next().unwrap().len_utf8();
                        i += width;
                        size += width;
                    }
                    if size > limits.string_bytes {
                        return Err(err("F_STRING_BYTES", "Decoded string exceeds limit", i));
                    }
                }
                Kind::String
            }
            b'=' | b'!' | b'<' | b'>' => {
                if bytes.get(i) == Some(&b'=') {
                    i += 1
                }
                Kind::Symbol
            }
            b'&' | b'|' if bytes.get(i) == Some(&c) => {
                i += 1;
                Kind::Symbol
            }
            b'(' | b')' | b':' | b',' | b'+' | b'-' | b'*' | b'/' | b'%' => Kind::Symbol,
            b'?' | b';' if syntax == Syntax::Exp05 => Kind::Symbol,
            b'@' if syntax == Syntax::Arbol => Kind::Symbol,
            _ => {
                return Err(err(
                    "L_TOKEN",
                    "Unknown source character",
                    start + s[start..].chars().next().unwrap().len_utf8(),
                ));
            }
        };
        out.push(Token {
            kind,
            span: Span { start, end: i },
        });
    }
    Ok(out)
}
