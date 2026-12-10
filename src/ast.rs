use crate::diagnostic::Span;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Type {
    Int,
    Bool,
    Str,
    Unit,
}

impl Type {
    pub fn name(self) -> &'static str {
        match self {
            Self::Int => "int",
            Self::Bool => "bool",
            Self::Str => "str",
            Self::Unit => "unit",
        }
    }
}

#[derive(Clone, Debug)]
pub(crate) struct Name {
    pub text: String,
    pub span: Span,
}

pub(crate) struct Program(pub Vec<Function>);

pub(crate) struct Function {
    pub name: Name,
    pub params: Vec<(Name, Type)>,
    pub result: Type,
    pub body: Block,
}

pub(crate) struct Block {
    pub statements: Vec<Stmt>,
    pub span: Span,
}

pub(crate) struct Stmt {
    pub kind: StmtKind,
    pub span: Span,
}

pub(crate) enum StmtKind {
    Let(Name, Expr),
    Print(Expr),
    Return(Option<Expr>),
    If(Expr, Block, Option<Block>),
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum Value {
    Int(i64),
    Bool(bool),
    Str(std::rc::Rc<str>),
    Unit,
}

impl Value {
    pub(crate) fn ty(&self) -> Type {
        match self {
            Self::Int(_) => Type::Int,
            Self::Bool(_) => Type::Bool,
            Self::Str(_) => Type::Str,
            Self::Unit => Type::Unit,
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub enum Unary {
    Neg,
    Not,
}

#[derive(Clone, Copy, Debug)]
pub enum Binary {
    Add,
    Sub,
    Mul,
    Div,
    Rem,
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    And,
    Or,
}

pub(crate) struct Expr {
    pub kind: ExprKind,
    pub span: Span,
}

pub(crate) enum ExprKind {
    Value(Value),
    Name(Name),
    Call(Name, Vec<Expr>),
    Unary(Unary, Box<Expr>),
    Binary(Binary, Box<Expr>, Box<Expr>),
}
