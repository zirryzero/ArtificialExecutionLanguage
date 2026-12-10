use std::fmt;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Span {
    pub start: usize,
    pub end: usize,
}

impl Span {
    pub(crate) fn through(self, other: Self) -> Self {
        Self { start: self.start, end: other.end }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Phase {
    Lex,
    Parse,
    Semantic,
    Runtime,
    Cli,
}

impl Phase {
    fn name(self) -> &'static str {
        match self {
            Self::Lex => "lex",
            Self::Parse => "parse",
            Self::Semantic => "semantic",
            Self::Runtime => "runtime",
            Self::Cli => "cli",
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Diagnostic {
    pub code: &'static str,
    pub phase: Phase,
    pub message: String,
    pub span: Option<Span>,
}

impl Diagnostic {
    pub fn new(phase: Phase, code: &'static str, message: impl Into<String>, span: impl Into<Option<Span>>) -> Self {
        Self { phase, code, message: message.into(), span: span.into() }
    }

    pub fn to_json(&self, path: Option<&str>) -> String {
        let path = path.map_or_else(|| "null".into(), json_string);
        let span = self.span.map_or_else(
            || "null".into(),
            |s| format!("{{\"start\":{},\"end\":{}}}", s.start, s.end),
        );
        format!(
            "{{\"schema_version\":1,\"severity\":\"error\",\"phase\":{},\"code\":{},\"message\":{},\"path\":{},\"span\":{}}}",
            json_string(self.phase.name()), json_string(self.code), json_string(&self.message), path, span
        )
    }
}

impl fmt::Display for Diagnostic {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{} [{}]: {}", self.phase.name(), self.code, self.message)
    }
}

impl std::error::Error for Diagnostic {}

pub(crate) fn json_string(value: &str) -> String {
    use std::fmt::Write;
    let mut result = String::from("\"");
    for ch in value.chars() {
        match ch {
            '"' => result.push_str("\\\""),
            '\\' => result.push_str("\\\\"),
            '\n' => result.push_str("\\n"),
            '\r' => result.push_str("\\r"),
            '\t' => result.push_str("\\t"),
            ch if ch <= '\u{1f}' => write!(result, "\\u{:04x}", u32::from(ch)).unwrap(),
            ch => result.push(ch),
        }
    }
    result.push('"');
    result
}
