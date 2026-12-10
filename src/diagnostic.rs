use crate::{FunctionId, Type};
use serde_json::{Value as Json, json};
use std::{fmt, ops::Range, rc::Rc};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Origin {
    source: Rc<str>,
    start: usize,
    end: usize,
}
impl Origin {
    /// Offsets are half-open UTF-8 byte boundaries within the supplied source.
    pub fn new(source: &str, text: &str, range: Range<usize>) -> Option<Self> {
        text.get(range.clone())?;
        Some(Self {
            source: source.into(),
            start: range.start,
            end: range.end,
        })
    }
    pub fn range(&self) -> Range<usize> {
        self.start..self.end
    }
    pub fn source(&self) -> &str {
        &self.source
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Category {
    Verification,
    Trap,
    Resource,
    Host,
}
impl Category {
    fn name(self) -> &'static str {
        match self {
            Self::Verification => "verification",
            Self::Trap => "trap",
            Self::Resource => "resource",
            Self::Host => "host",
        }
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Diagnostic {
    pub code: &'static str,
    pub category: Category,
    pub subject: Option<FunctionId>,
    pub origin: Option<Origin>,
    pub expected: Vec<Type>,
    pub actual: Option<Type>,
    pub detail: Json,
    pub message: &'static str,
}

pub type Checked<T> = Result<T, Box<Diagnostic>>;

impl Diagnostic {
    pub(crate) fn new(category: Category, code: &'static str, message: &'static str) -> Box<Self> {
        Box::new(Self {
            category,
            code,
            message,
            subject: None,
            origin: None,
            expected: vec![],
            actual: None,
            detail: Json::Null,
        })
    }
    pub fn to_json(&self) -> Json {
        let phase = match self.category {
            Category::Verification => "verify",
            Category::Trap | Category::Resource => "runtime",
            Category::Host => "host",
        };
        json!({"schema":1,"code":self.code,"phase":phase,"category":self.category.name(),"severity":"error",
            "subject":self.subject.as_ref().map(|f|json!(["fn",f.0.as_ref()])),
            "span":self.origin.as_ref().map(|s|json!({"source":s.source(),"start":s.start,"end":s.end})),
            "expected":self.expected.iter().map(|t|t.name()).collect::<Vec<_>>(),"actual":self.actual.map(Type::name),
            "detail":self.detail,"message":self.message})
    }
}
impl fmt::Display for Diagnostic {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}
impl std::error::Error for Diagnostic {}
