use crate::parse::{Decl, Expr, Form, Item};
use crate::{Error, Result, Span};
use axl::{Binary, Type, Unary};
use std::collections::{BTreeMap, BTreeSet};

pub(super) struct ResolvedDecl<'a> {
    pub name: &'a str,
    pub params: Vec<(&'a str, Type, Span)>,
    pub result: Type,
}

pub(super) struct ResolvedItem<'a> {
    pub decl: ResolvedDecl<'a>,
    pub body: Expr<'a>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct TypeVar(usize);

struct VarState {
    parent: usize,
    rank: u8,
    concrete: Option<Type>,
    non_unit: Option<Span>,
    origin: Span,
}

/// Deterministic, iterative Union-Find monomorphic type unifier over `{Int, Bool, Str, Unit}`.
/// Bounded linearly in `functions * (parameters + 1) + nodes` with zero recursion in `find`.
struct Unifier {
    vars: Vec<VarState>,
}

impl Unifier {
    fn new() -> Self {
        Self { vars: Vec::new() }
    }

    fn fresh(&mut self, origin: Span, concrete: Option<Type>) -> TypeVar {
        let id = self.vars.len();
        self.vars.push(VarState {
            parent: id,
            rank: 0,
            concrete,
            non_unit: None,
            origin,
        });
        TypeVar(id)
    }

    fn find(&mut self, mut x: usize) -> usize {
        while self.vars[x].parent != x {
            let grand = self.vars[self.vars[x].parent].parent;
            self.vars[x].parent = grand;
            x = grand;
        }
        x
    }

    fn resolve(&mut self, v: TypeVar) -> Option<Type> {
        let r = self.find(v.0);
        self.vars[r].concrete
    }

    fn require_non_unit(&mut self, v: TypeVar, span: Span) -> Result<()> {
        let r = self.find(v.0);
        if self.vars[r].concrete == Some(Type::Unit) {
            return Err(unit_operand_error(span));
        }
        if self.vars[r].non_unit.is_none() {
            self.vars[r].non_unit = Some(span);
        }
        Ok(())
    }

    fn unify_concrete(&mut self, v: TypeVar, expected: Type, span: Span) -> Result<()> {
        let r = self.find(v.0);
        if let Some(actual) = self.vars[r].concrete {
            return if actual == expected {
                Ok(())
            } else {
                Err(mismatch(actual, expected, span))
            };
        }
        if expected == Type::Unit
            && let Some(nu_span) = self.vars[r].non_unit
        {
            return Err(unit_operand_error(nu_span));
        }
        self.vars[r].concrete = Some(expected);
        Ok(())
    }

    fn unify(&mut self, a: TypeVar, b: TypeVar, span: Span) -> Result<()> {
        let ra = self.find(a.0);
        let rb = self.find(b.0);
        if ra == rb {
            return Ok(());
        }
        let ca = self.vars[ra].concrete;
        let cb = self.vars[rb].concrete;
        let merged_concrete = match (ca, cb) {
            (Some(ta), Some(tb)) if ta != tb => return Err(mismatch(tb, ta, span)),
            (Some(t), _) | (_, Some(t)) => Some(t),
            (None, None) => None,
        };
        let merged_non_unit = self.vars[ra].non_unit.or(self.vars[rb].non_unit);
        if merged_concrete == Some(Type::Unit)
            && let Some(nu_span) = merged_non_unit
        {
            return Err(unit_operand_error(nu_span));
        }
        let (root, child) = if self.vars[ra].rank < self.vars[rb].rank {
            (rb, ra)
        } else {
            if self.vars[ra].rank == self.vars[rb].rank {
                self.vars[ra].rank = self.vars[ra].rank.saturating_add(1);
            }
            (ra, rb)
        };
        self.vars[child].parent = root;
        self.vars[root].concrete = merged_concrete;
        self.vars[root].non_unit = merged_non_unit;
        Ok(())
    }
}

fn resolve_err(code: &'static str, s: Span, msg: &'static str) -> Error {
    Error::new("resolve", code, Some(s), msg)
}

fn mismatch(actual: Type, expected: Type, s: Span) -> Error {
    let mut e = Error::new(
        "type",
        "T_MISMATCH",
        Some(s),
        "Incompatible expression type",
    );
    e.expected = Some(expected);
    e.actual = Some(actual);
    e
}

fn unit_operand_error(s: Span) -> Error {
    let mut e = Error::new(
        "type",
        "T_UNIT_OPERAND",
        Some(s),
        "Expected int, str or bool",
    );
    e.actual = Some(Type::Unit);
    e
}

fn ambiguous(s: Span) -> Error {
    Error::new(
        "type",
        "T_AMBIGUOUS",
        Some(s),
        "Cannot infer concrete type; add an explicit annotation",
    )
}

struct PendingFn<'a> {
    decl: Decl<'a>,
    body: Expr<'a>,
    param_vars: Vec<TypeVar>,
    result_var: TypeVar,
}

/// Resolve and infer all function parameter and return types deterministically.
/// Rejects unresolved/ambiguous types (`T_AMBIGUOUS`) and type conflicts (`T_MISMATCH` / `T_UNIT_OPERAND`).
pub(super) fn resolve_signatures<'a>(items: Vec<Item<'a>>) -> Result<Vec<ResolvedItem<'a>>> {
    let mut unifier = Unifier::new();
    let mut sig_vars: BTreeMap<&'a str, (Vec<TypeVar>, TypeVar)> = BTreeMap::new();
    let mut pending: Vec<PendingFn<'a>> = Vec::with_capacity(items.len());

    // Pass 1: Register all function headers (supporting forward references and mutual recursion).
    for item in items {
        let decl = item.header.unwrap_or_else(|| Decl {
            name: "main",
            span: item.body.span,
            params: vec![],
            result: Some(Type::Unit),
        });
        if sig_vars.contains_key(decl.name) {
            return Err(resolve_err(
                "N_DUP_FUNCTION",
                decl.span,
                "Function defined twice (including implicit entry)",
            ));
        }
        if decl.name == "main"
            && (!decl.params.is_empty() || decl.result.is_some_and(|t| t != Type::Unit))
        {
            return Err(resolve_err(
                "N_ENTRY",
                decl.span,
                "Entry must take zero parameters and return unit",
            ));
        }
        let param_vars: Vec<TypeVar> = decl
            .params
            .iter()
            .map(|&(_, ty, span)| unifier.fresh(span, ty))
            .collect();
        let res_init = if decl.name == "main" {
            Some(Type::Unit)
        } else {
            decl.result
        };
        let result_var = unifier.fresh(decl.span, res_init);
        sig_vars.insert(decl.name, (param_vars.clone(), result_var));
        pending.push(PendingFn {
            decl,
            body: item.body,
            param_vars,
            result_var,
        });
    }

    if !sig_vars.contains_key("main") {
        return Err(Error::new(
            "resolve",
            "N_ENTRY",
            None,
            "Missing entry point",
        ));
    }

    // Pass 2: Collect and unify constraints across all function bodies.
    for func in &pending {
        let mut names: BTreeSet<&'a str> = BTreeSet::new();
        let mut scope: BTreeMap<&'a str, TypeVar> = BTreeMap::new();
        for (&(pname, _, pspan), &pvar) in func.decl.params.iter().zip(&func.param_vars) {
            if !names.insert(pname) {
                return Err(resolve_err(
                    "N_DUP_BIND",
                    pspan,
                    "Repeated binding within function",
                ));
            }
            scope.insert(pname, pvar);
        }
        let mut checker = InferCtx {
            unifier: &mut unifier,
            sig_vars: &sig_vars,
            names: &mut names,
            scope: &mut scope,
        };
        let body_var = checker.infer_expr(&func.body)?;
        unifier.unify(func.result_var, body_var, func.body.span)?;
    }

    // Pass 3: Materialize concrete signatures; reject any unresolved type variable.
    let mut resolved = Vec::with_capacity(pending.len());
    for func in pending {
        let mut params = Vec::with_capacity(func.decl.params.len());
        for ((pname, _, pspan), pvar) in func.decl.params.into_iter().zip(func.param_vars) {
            let ty = unifier.resolve(pvar).ok_or_else(|| ambiguous(pspan))?;
            params.push((pname, ty, pspan));
        }
        let result = unifier
            .resolve(func.result_var)
            .ok_or_else(|| ambiguous(func.decl.span))?;
        resolved.push(ResolvedItem {
            decl: ResolvedDecl {
                name: func.decl.name,
                params,
                result,
            },
            body: func.body,
        });
    }

    // Defense in depth: ensure no internal/expression type variable remains ambiguous.
    for id in 0..unifier.vars.len() {
        let origin = unifier.vars[id].origin;
        if unifier.resolve(TypeVar(id)).is_none() {
            return Err(ambiguous(origin));
        }
    }

    Ok(resolved)
}

struct InferCtx<'a, 'b> {
    unifier: &'b mut Unifier,
    sig_vars: &'b BTreeMap<&'a str, (Vec<TypeVar>, TypeVar)>,
    names: &'b mut BTreeSet<&'a str>,
    scope: &'b mut BTreeMap<&'a str, TypeVar>,
}

impl<'a> InferCtx<'a, '_> {
    fn infer_expr(&mut self, e: &Expr<'a>) -> Result<TypeVar> {
        let kids = &e.children;
        match &e.form {
            Form::Value(v) => Ok(self.unifier.fresh(e.span, Some(v.ty()))),
            Form::Ref(name) => self
                .scope
                .get(name)
                .copied()
                .ok_or_else(|| resolve_err("N_BIND", e.span, "Unbound name")),
            Form::Call(name) => {
                let (pvars, rvar) = self
                    .sig_vars
                    .get(name)
                    .ok_or_else(|| resolve_err("N_CALLEE", e.span, "Unknown function"))?;
                if pvars.len() != kids.len() {
                    return Err(resolve_err(
                        "N_ARITY",
                        e.span,
                        "Argument count differs from signature",
                    ));
                }
                for (child, &pvar) in kids.iter().zip(pvars) {
                    let arg_var = self.infer_expr(child)?;
                    self.unifier.unify(pvar, arg_var, child.span)?;
                }
                Ok(*rvar)
            }
            Form::Let(name, span) => {
                if !self.names.insert(name) {
                    return Err(resolve_err(
                        "N_DUP_BIND",
                        *span,
                        "Repeated binding within function",
                    ));
                }
                let init_var = self.infer_expr(&kids[0])?;
                self.scope.insert(name, init_var);
                let body_var = self.infer_expr(&kids[1])?;
                self.scope.remove(name);
                Ok(body_var)
            }
            Form::Unary(op) => {
                let expected = match op {
                    Unary::Not => Type::Bool,
                    Unary::Neg => Type::Int,
                };
                let arg_var = self.infer_expr(&kids[0])?;
                self.unifier
                    .unify_concrete(arg_var, expected, kids[0].span)?;
                Ok(self.unifier.fresh(e.span, Some(expected)))
            }
            Form::Binary(op) => {
                use Binary::*;
                let left = self.infer_expr(&kids[0])?;
                let right = self.infer_expr(&kids[1])?;
                match op {
                    And | Or => {
                        self.unifier
                            .unify_concrete(left, Type::Bool, kids[0].span)?;
                        self.unifier
                            .unify_concrete(right, Type::Bool, kids[1].span)?;
                        Ok(self.unifier.fresh(e.span, Some(Type::Bool)))
                    }
                    Lt | Le | Gt | Ge => {
                        self.unifier.unify_concrete(left, Type::Int, kids[0].span)?;
                        self.unifier
                            .unify_concrete(right, Type::Int, kids[1].span)?;
                        Ok(self.unifier.fresh(e.span, Some(Type::Bool)))
                    }
                    Eq | Ne => {
                        self.unifier.require_non_unit(left, kids[0].span)?;
                        self.unifier.require_non_unit(right, kids[1].span)?;
                        self.unifier.unify(left, right, kids[1].span)?;
                        Ok(self.unifier.fresh(e.span, Some(Type::Bool)))
                    }
                    Add | Sub | Mul | Div | Rem => {
                        self.unifier.unify_concrete(left, Type::Int, kids[0].span)?;
                        self.unifier
                            .unify_concrete(right, Type::Int, kids[1].span)?;
                        Ok(self.unifier.fresh(e.span, Some(Type::Int)))
                    }
                }
            }
            Form::Print => {
                let arg = self.infer_expr(&kids[0])?;
                self.unifier.require_non_unit(arg, kids[0].span)?;
                Ok(self.unifier.fresh(e.span, Some(Type::Unit)))
            }
            Form::If => {
                let cond = self.infer_expr(&kids[0])?;
                self.unifier
                    .unify_concrete(cond, Type::Bool, kids[0].span)?;
                let then_v = self.infer_expr(&kids[1])?;
                let else_v = self.infer_expr(&kids[2])?;
                self.unifier.unify(then_v, else_v, kids[2].span)?;
                Ok(then_v)
            }
            Form::Seq => {
                let first = self.infer_expr(&kids[0])?;
                self.unifier
                    .unify_concrete(first, Type::Unit, kids[0].span)?;
                self.infer_expr(&kids[1])
            }
        }
    }
}
