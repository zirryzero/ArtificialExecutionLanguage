#![forbid(unsafe_code)]
//! Reference frontend; the core has no dependency on this crate.
mod lex;
mod lower;
mod parse;
pub mod wire;
use axl::{Type, VerifiedModule};
use serde_json::{Value, json};
pub const SURFACE_VERSION: &str = "infija@1";
pub const MAX_DEPTH: usize = 48;
#[derive(Clone, Copy, Debug)]
pub struct Limits {
    pub source_bytes: usize,
    pub tokens: usize,
    pub depth: usize,
    pub functions: usize,
    pub parameters: usize,
    pub nodes: usize,
    pub string_bytes: usize,
    pub diagnostic_bytes: usize,
}
impl Default for Limits {
    fn default() -> Self {
        Self {
            source_bytes: 1 << 20,
            tokens: 100_000,
            depth: 32,
            functions: 1024,
            parameters: 128,
            nodes: 50_000,
            string_bytes: 64 << 10,
            diagnostic_bytes: 4096,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Span {
    pub start: usize,
    pub end: usize,
}
#[derive(Debug)]
pub struct Error {
    pub phase: &'static str,
    pub code: &'static str,
    pub span: Option<Span>,
    pub message: &'static str,
    pub expected: Option<Type>,
    pub expected_token: Option<&'static str>,
    pub actual: Option<Type>,
    pub core: Option<Box<axl::Diagnostic>>,
}
impl Error {
    pub(crate) fn new(
        phase: &'static str,
        code: &'static str,
        span: Option<Span>,
        message: &'static str,
    ) -> Self {
        Self {
            phase,
            code,
            span,
            message,
            expected: None,
            expected_token: None,
            actual: None,
            core: None,
        }
    }
    pub fn json(&self, source: &str) -> Value {
        if let Some(d) = &self.core {
            return d.to_json();
        }
        json!({"schema":1,"severity":"error","phase":self.phase,"code":self.code,"message":self.message,
            "span":self.span.map(|s|json!({"source":source,"start":s.start,"end":s.end})),
            "expected":self.expected.iter().map(|t|t.name()).collect::<Vec<_>>(),"actual":self.actual.map(Type::name),
            "expected_token":self.expected_token})
    }
}
pub(crate) type Result<T> = std::result::Result<T, Error>;
pub trait Frontend {
    fn version(&self) -> &'static str;
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule>;
}
pub struct Infix;
impl Frontend for Infix {
    fn version(&self) -> &'static str {
        SURFACE_VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        if limits.depth > MAX_DEPTH || limits.diagnostic_bytes < 128 {
            return Err(Error::new(
                "config",
                "F_LIMIT_CONFIG",
                None,
                "Invalid nesting or diagnostic budget",
            ));
        }
        if label.len() > 1024 {
            return Err(Error::new(
                "config",
                "F_SOURCE_LABEL",
                None,
                "Source label exceeds 1024 bytes",
            ));
        }
        if source.len() > limits.source_bytes {
            return Err(Error::new(
                "lex",
                "F_SOURCE_BYTES",
                None,
                "Source byte limit exceeded",
            ));
        }
        let text = std::str::from_utf8(source).map_err(|e| {
            Error::new(
                "lex",
                "L_UTF8",
                Some(Span {
                    start: e.valid_up_to(),
                    end: e.valid_up_to() + e.error_len().unwrap_or(source.len() - e.valid_up_to()),
                }),
                "Invalid UTF-8",
            )
        })?;
        let tokens = lex::lex(text, limits)?;
        let unit = parse::parse(text, &tokens, limits)?;
        let program = lower::lower(unit, text, label)?;
        axl::verify(program).map_err(|d| Error {
            phase: "verify",
            code: d.code,
            span: None,
            message: d.message,
            expected: None,
            expected_token: None,
            actual: None,
            core: Some(d),
        })
    }
}
pub fn surface(name: &str) -> Result<&'static dyn Frontend> {
    match name {
        "infija" | SURFACE_VERSION => Ok(&Infix),
        _ => Err(Error::new(
            "config",
            "F_SURFACE",
            None,
            "Unsupported surface revision",
        )),
    }
}
