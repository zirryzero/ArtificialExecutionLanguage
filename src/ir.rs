use crate::Origin;
use std::{collections::BTreeMap, rc::Rc};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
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

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Value {
    Int(i64),
    Bool(bool),
    Str(Rc<str>),
    Unit,
}
impl Value {
    pub fn ty(&self) -> Type {
        match self {
            Self::Int(_) => Type::Int,
            Self::Bool(_) => Type::Bool,
            Self::Str(_) => Type::Str,
            Self::Unit => Type::Unit,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct FunctionId(pub Rc<str>);
impl From<&str> for FunctionId {
    fn from(name: &str) -> Self {
        Self(name.into())
    }
}
impl FunctionId {
    pub fn binding(&self, name: &str) -> BindingId {
        BindingId {
            function: self.clone(),
            name: name.into(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct BindingId {
    pub function: FunctionId,
    pub name: Rc<str>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Unary {
    Neg,
    Not,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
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

/// An occurrence index, local to one function and one construction.
pub type NodeId = usize;
#[derive(Clone, Debug)]
pub enum Op {
    Literal(Value),
    Ref(BindingId),
    Call(FunctionId, Vec<NodeId>),
    Let(BindingId, NodeId, NodeId),
    If(NodeId, NodeId, NodeId),
    Seq(NodeId, NodeId),
    Print(NodeId),
    Unary(Unary, NodeId),
    Binary(Binary, NodeId, NodeId),
}
impl Op {
    pub(crate) fn children(&self) -> impl DoubleEndedIterator<Item = NodeId> + '_ {
        let (fixed, args): (_, &[NodeId]) = match self {
            Self::Literal(_) | Self::Ref(_) => ([None; 3], &[]),
            Self::Call(_, args) => ([None; 3], args),
            Self::Print(a) | Self::Unary(_, a) => ([Some(*a), None, None], &[]),
            Self::Let(_, a, b) | Self::Seq(a, b) | Self::Binary(_, a, b) => {
                ([Some(*a), Some(*b), None], &[])
            }
            Self::If(c, a, b) => ([Some(*c), Some(*a), Some(*b)], &[]),
        };
        fixed.into_iter().flatten().chain(args.iter().copied())
    }
}
#[derive(Clone, Debug)]
pub struct Node {
    pub ty: Type,
    pub op: Op,
}

#[derive(Clone, Debug)]
pub struct Function {
    pub id: FunctionId,
    pub params: Vec<(BindingId, Type)>,
    pub result: Type,
    pub nodes: Vec<Node>,
    pub root: NodeId,
    pub provenance: BTreeMap<NodeId, Origin>,
}
impl Function {
    pub fn new(name: &str, result: Type) -> Self {
        Self {
            id: name.into(),
            params: vec![],
            result,
            nodes: vec![],
            root: 0,
            provenance: BTreeMap::new(),
        }
    }
    pub fn parameter(&mut self, name: &str, ty: Type) -> BindingId {
        let id = self.id.binding(name);
        self.params.push((id.clone(), ty));
        id
    }
    /// Appends an expression and sets it as the current root.
    pub fn push(&mut self, ty: Type, op: Op) -> NodeId {
        self.root = self.nodes.len();
        self.nodes.push(Node { ty, op });
        self.root
    }
}
#[derive(Clone, Debug, Default)]
pub struct Program(pub Vec<Function>);
