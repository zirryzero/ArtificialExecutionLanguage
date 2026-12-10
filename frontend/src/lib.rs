#![forbid(unsafe_code)]
//! Reference and experimental frontends; the core has no dependency on this crate.
pub mod agent;
pub mod graph;
mod infer;
mod lex;
mod lower;
pub mod modules;
pub mod packed;
mod parse;
pub mod templates;
pub mod wire;
use axl::{Type, VerifiedModule};
use serde_json::{Value, json};
pub const SURFACE_VERSION: &str = "infija@1";
pub const EXP04_SURFACE_VERSION: &str = "exp04@1";
pub const EXP05_SURFACE_VERSION: &str = "exp05@1";
pub const EXP07_SURFACE_VERSION: &str = "exp07@1";
pub const ARBOL_SURFACE_VERSION: &str = "arbol@1";
pub const SUPPORTED_SURFACES: &[&str] = &[
    SURFACE_VERSION,
    EXP04_SURFACE_VERSION,
    EXP05_SURFACE_VERSION,
    EXP07_SURFACE_VERSION,
    ARBOL_SURFACE_VERSION,
];
pub const MAX_DEPTH: usize = 48;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Syntax {
    Infix,
    Exp04,
    Exp05,
    Exp07,
    Arbol,
}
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
fn compile_with_syntax(
    source: &[u8],
    label: &str,
    limits: Limits,
    syntax: Syntax,
) -> Result<VerifiedModule> {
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
    let tokens = lex::lex(text, limits, syntax)?;
    let unit = parse::parse(text, &tokens, limits, syntax)?;
    let resolved = infer::resolve_signatures(unit)?;
    let program = lower::lower(resolved, text, label)?;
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

pub struct Infix;
impl Frontend for Infix {
    fn version(&self) -> &'static str {
        SURFACE_VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        compile_with_syntax(source, label, limits, Syntax::Infix)
    }
}

pub struct Exp04;
impl Frontend for Exp04 {
    fn version(&self) -> &'static str {
        EXP04_SURFACE_VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        compile_with_syntax(source, label, limits, Syntax::Exp04)
    }
}

pub struct Exp05;
impl Frontend for Exp05 {
    fn version(&self) -> &'static str {
        EXP05_SURFACE_VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        compile_with_syntax(source, label, limits, Syntax::Exp05)
    }
}

pub struct Exp07;
impl Frontend for Exp07 {
    fn version(&self) -> &'static str {
        EXP07_SURFACE_VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        compile_with_syntax(source, label, limits, Syntax::Exp07)
    }
}

pub struct Arbol;
impl Frontend for Arbol {
    fn version(&self) -> &'static str {
        ARBOL_SURFACE_VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        compile_with_syntax(source, label, limits, Syntax::Arbol)
    }
}

pub fn surface(name: &str) -> Result<&'static dyn Frontend> {
    match name {
        "infija" | SURFACE_VERSION => Ok(&Infix),
        "exp04" | EXP04_SURFACE_VERSION => Ok(&Exp04),
        "exp05" | EXP05_SURFACE_VERSION => Ok(&Exp05),
        "exp07" | EXP07_SURFACE_VERSION => Ok(&Exp07),
        "arbol" | ARBOL_SURFACE_VERSION => Ok(&Arbol),
        "exp14" | graph::VERSION => Ok(&graph::Exp14),
        "exp19" | templates::VERSION => Ok(&templates::Exp19),
        _ => Err(Error::new(
            "config",
            "F_SURFACE",
            None,
            "Unsupported surface revision",
        )),
    }
}
