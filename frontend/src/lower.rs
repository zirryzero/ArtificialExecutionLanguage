use crate::parse::{Decl, Expr, Form, Item};
use crate::{Error, Result, Span};
use axl::{Binary, BindingId, Function, NodeId, Op, Origin, Program, Type, Unary};
use std::collections::{BTreeMap, BTreeSet};

fn err(code: &'static str, s: Span, msg: &'static str) -> Error {
    Error::new("resolve", code, Some(s), msg)
}
fn require(actual: Type, expected: Type, s: Span) -> Result<()> {
    if actual == expected {
        return Ok(());
    }
    let mut e = Error::new(
        "type",
        "T_MISMATCH",
        Some(s),
        "Incompatible expression type",
    );
    e.expected = Some(expected);
    e.actual = Some(actual);
    Err(e)
}
pub(super) fn lower(items: Vec<Item<'_>>, source: &str, label: &str) -> Result<Program> {
    let mut signatures = BTreeMap::new();
    let mut bodies = Vec::new();
    for item in items {
        let d = item.header.unwrap_or_else(|| Decl {
            name: "main",
            span: item.body.span,
            params: vec![],
            result: Type::Unit,
        });
        if signatures
            .insert(
                d.name,
                (d.params.iter().map(|p| p.1).collect::<Vec<_>>(), d.result),
            )
            .is_some()
        {
            return Err(err(
                "N_DUP_FUNCTION",
                d.span,
                "Function defined twice (including implicit entry)",
            ));
        }
        if d.name == "main" && (!d.params.is_empty() || d.result != Type::Unit) {
            return Err(err(
                "N_ENTRY",
                d.span,
                "Entry must take zero parameters and return unit",
            ));
        }
        bodies.push((d, item.body));
    }
    if !signatures.contains_key("main") {
        return Err(Error::new(
            "resolve",
            "N_ENTRY",
            None,
            "Missing entry point",
        ));
    }
    let mut program = Program::default();
    for (d, body) in bodies {
        let mut ctx = Context {
            fun: Function::new(d.name, d.result),
            signatures: &signatures,
            names: BTreeSet::new(),
            scope: BTreeMap::new(),
            source,
            label,
        };
        for (name, ty, span) in d.params {
            ctx.declare(name, span)?;
            let id = ctx.fun.parameter(name, ty);
            ctx.scope.insert(name, (id, ty));
        }
        let (_, ty) = ctx.emit(&body)?;
        require(ty, d.result, body.span)?;
        program.0.push(ctx.fun);
    }
    Ok(program)
}
type Signatures<'a> = BTreeMap<&'a str, (Vec<Type>, Type)>;
struct Context<'a, 'b> {
    fun: Function,
    signatures: &'b Signatures<'a>,
    names: BTreeSet<&'a str>,
    scope: BTreeMap<&'a str, (BindingId, Type)>,
    source: &'b str,
    label: &'b str,
}
impl<'a> Context<'a, '_> {
    fn declare(&mut self, name: &'a str, span: Span) -> Result<()> {
        if !self.names.insert(name) {
            Err(err("N_DUP_BIND", span, "Repeated binding within function"))
        } else {
            Ok(())
        }
    }
    fn emit(&mut self, e: &Expr<'a>) -> Result<(NodeId, Type)> {
        let kids = &e.children;
        let (op, ty) = match &e.form {
            Form::Value(v) => (Op::Literal(v.clone()), v.ty()),
            Form::Ref(name) => {
                let (id, ty) = self
                    .scope
                    .get(name)
                    .ok_or_else(|| err("N_BIND", e.span, "Unbound name"))?;
                (Op::Ref(id.clone()), *ty)
            }
            Form::Call(name) => {
                let (params, r) = self
                    .signatures
                    .get(name)
                    .ok_or_else(|| err("N_CALLEE", e.span, "Unknown function"))?;
                if params.len() != kids.len() {
                    return Err(err(
                        "N_ARITY",
                        e.span,
                        "Argument count differs from signature",
                    ));
                }
                let mut ids = Vec::with_capacity(kids.len());
                for (child, &expected) in kids.iter().zip(params) {
                    let (id, ty) = self.emit(child)?;
                    require(ty, expected, child.span)?;
                    ids.push(id)
                }
                (Op::Call((*name).into(), ids), *r)
            }
            Form::Let(name, span) => {
                self.declare(name, *span)?;
                let (a, ty) = self.emit(&kids[0])?;
                let id = self.fun.id.binding(name);
                self.scope.insert(name, (id.clone(), ty));
                let (b, res) = self.emit(&kids[1])?;
                self.scope.remove(name);
                (Op::Let(id, a, b), res)
            }
            Form::Unary(op) => {
                let (a, t) = self.emit(&kids[0])?;
                let r = match op {
                    Unary::Not => Type::Bool,
                    Unary::Neg => Type::Int,
                };
                require(t, r, kids[0].span)?;
                (Op::Unary(*op, a), r)
            }
            Form::Binary(op) => {
                use Binary::*;
                let (a, t) = self.emit(&kids[0])?;
                let (operand, result) = match op {
                    And | Or => (Type::Bool, Type::Bool),
                    Lt | Le | Gt | Ge => (Type::Int, Type::Bool),
                    Eq | Ne => {
                        printable(t, kids[0].span)?;
                        (t, Type::Bool)
                    }
                    _ => (Type::Int, Type::Int),
                };
                require(t, operand, kids[0].span)?;
                let (b, u) = self.emit(&kids[1])?;
                require(u, operand, kids[1].span)?;
                (Op::Binary(*op, a, b), result)
            }
            Form::Print => {
                let (a, t) = self.emit(&kids[0])?;
                printable(t, kids[0].span)?;
                (Op::Print(a), Type::Unit)
            }
            Form::If => {
                let (c, t) = self.emit(&kids[0])?;
                require(t, Type::Bool, kids[0].span)?;
                let (a, t) = self.emit(&kids[1])?;
                let (b, u) = self.emit(&kids[2])?;
                require(u, t, kids[2].span)?;
                (Op::If(c, a, b), t)
            }
            Form::Seq => {
                let (a, t) = self.emit(&kids[0])?;
                require(t, Type::Unit, kids[0].span)?;
                let (b, t) = self.emit(&kids[1])?;
                (Op::Seq(a, b), t)
            }
        };
        let index = self.fun.push(ty, op);
        let origin = Origin::new(self.label, self.source, e.span.start..e.span.end)
            .expect("lexer supplied UTF-8 range");
        self.fun.provenance.insert(index, origin);
        Ok((index, ty))
    }
}
fn printable(t: Type, s: Span) -> Result<()> {
    if t != Type::Unit {
        return Ok(());
    }
    let mut d = Error::new(
        "type",
        "T_UNIT_OPERAND",
        Some(s),
        "Expected int, str or bool",
    );
    d.actual = Some(t);
    Err(d)
}
