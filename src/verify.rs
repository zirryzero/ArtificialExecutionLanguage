use crate::*;
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};

/// Only this module can construct the seal. Published IR is immutable.
#[derive(Debug)]
pub struct VerifiedModule {
    functions: BTreeMap<FunctionId, Function>,
}
impl VerifiedModule {
    pub(crate) fn functions(&self) -> &BTreeMap<FunctionId, Function> {
        &self.functions
    }
}

fn fault(
    f: &Function,
    node: Option<NodeId>,
    code: &'static str,
    message: &'static str,
) -> Box<Diagnostic> {
    let mut d = Diagnostic::new(Category::Verification, code, message);
    d.subject = Some(f.id.clone());
    d.origin = node.and_then(|i| f.provenance.get(&i)).cloned();
    d.detail = json!({"node":node});
    d
}
fn expect(f: &Function, i: NodeId, types: &[Type], code: &'static str) -> Checked<()> {
    let actual = f.nodes[i].ty;
    if types.contains(&actual) {
        return Ok(());
    }
    let mut d = fault(f, Some(i), code, "Incompatible expression type");
    d.expected = types.to_vec();
    d.actual = Some(actual);
    Err(d)
}
fn key(name: &str) -> bool {
    !name.is_empty() && name.is_ascii()
}

pub fn verify(program: Program) -> Checked<VerifiedModule> {
    let mut functions = BTreeMap::new();
    for f in program.0 {
        if !key(&f.id.0) {
            return Err(fault(&f, None, "V_ID", "Invalid function identity"));
        }
        if functions.contains_key(&f.id) {
            return Err(fault(&f, None, "V_DUP_FUNCTION", "Duplicate function"));
        }
        functions.insert(f.id.clone(), f);
    }
    let Some(main) = functions.get(&FunctionId::from("main")) else {
        let mut d = Diagnostic::new(Category::Verification, "V_MAIN", "Missing entry function");
        d.subject = Some("main".into());
        return Err(d);
    };
    if !main.params.is_empty() || main.result != Type::Unit {
        let mut d = fault(
            main,
            None,
            "V_ENTRY",
            "Entry requires zero parameters and unit result",
        );
        d.expected = vec![Type::Unit];
        d.actual = Some(main.result);
        d.detail = json!({"expected_arity":0,"actual_arity":main.params.len()});
        return Err(d);
    }
    for f in functions.values() {
        verify_tree(f)?;
        verify_body(f, &functions)?;
    }
    Ok(VerifiedModule { functions })
}

fn verify_tree(f: &Function) -> Checked<()> {
    let mut seen = vec![false; f.nodes.len()];
    let Some(root) = seen.get_mut(f.root) else {
        return Err(fault(f, Some(f.root), "V_INDEX", "Unknown root index"));
    };
    *root = true;
    let mut stack = vec![f.root];
    while let Some(i) = stack.pop() {
        for child in f.nodes[i].op.children().rev() {
            let issue = match seen.get_mut(child) {
                None => Some(("V_INDEX", "Unknown child index")),
                Some(true) => Some(("V_REVISIT", "Cycle or repeated child")),
                Some(slot) => {
                    *slot = true;
                    None
                }
            };
            if let Some((code, message)) = issue {
                let mut d = fault(f, Some(i), code, message);
                d.detail = json!({"node":i,"child":child});
                return Err(d);
            }
            stack.push(child);
        }
    }
    if let Some(i) = seen.iter().position(|v| !v) {
        return Err(fault(f, Some(i), "V_ORPHAN", "Unreachable node"));
    }
    if let Some((&i, _)) = f.provenance.last_key_value()
        && i >= f.nodes.len()
    {
        return Err(fault(f, Some(i), "V_ORIGIN", "Unknown provenance node"));
    }
    Ok(())
}

fn declare<'a>(
    f: &Function,
    id: &'a BindingId,
    i: Option<NodeId>,
    names: &mut BTreeSet<&'a BindingId>,
) -> Checked<()> {
    let error = if id.function != f.id || !key(&id.name) {
        Some(("V_BIND_ID", "Invalid qualified binding identity"))
    } else if !names.insert(id) {
        Some(("V_DUP_BIND", "Duplicate binding"))
    } else {
        None
    };
    if let Some((code, message)) = error {
        let mut d = fault(f, i, code, message);
        d.detail = json!({"node":i,"binding":["bind",id.function.0.as_ref(),id.name.as_ref()]});
        return Err(d);
    }
    Ok(())
}

enum Visit<'a> {
    Node(NodeId),
    Bind(&'a BindingId, Type),
    Unbind(&'a BindingId),
}
fn verify_body(f: &Function, functions: &BTreeMap<FunctionId, Function>) -> Checked<()> {
    let mut names = BTreeSet::new();
    let mut scope = BTreeMap::new();
    for (id, ty) in &f.params {
        declare(f, id, None, &mut names)?;
        scope.insert(id, *ty);
    }
    let mut work = vec![Visit::Node(f.root)];
    while let Some(action) = work.pop() {
        let i = match action {
            Visit::Bind(id, ty) => {
                scope.insert(id, ty);
                continue;
            }
            Visit::Unbind(id) => {
                scope.remove(id);
                continue;
            }
            Visit::Node(i) => i,
        };
        let op = &f.nodes[i].op;
        let ty = match op {
            Op::Literal(v) => v.ty(),
            Op::Ref(id) => *scope.get(id).ok_or_else(|| {
                let mut d = fault(f, Some(i), "V_REF", "Binding outside its lexical scope");
                d.detail =
                    json!({"node":i,"binding":["bind",id.function.0.as_ref(),id.name.as_ref()]});
                d
            })?,
            Op::Call(id, args) => {
                let callee = functions.get(id).ok_or_else(|| {
                    let mut d = fault(f, Some(i), "V_CALLEE", "Unknown callee");
                    d.detail = json!({"node":i,"callee":id.0.as_ref()});
                    d
                })?;
                if args.len() != callee.params.len() {
                    let mut d = fault(
                        f,
                        Some(i),
                        "V_ARITY",
                        "Argument count differs from signature",
                    );
                    d.detail = json!({"node":i,"expected_arity":callee.params.len(),"actual_arity":args.len()});
                    return Err(d);
                }
                for (&arg, (_, ty)) in args.iter().zip(&callee.params) {
                    expect(f, arg, &[*ty], "T_ARGUMENT")?;
                }
                callee.result
            }
            Op::Let(id, init, body) => {
                declare(f, id, Some(i), &mut names)?;
                work.extend([
                    Visit::Unbind(id),
                    Visit::Node(*body),
                    Visit::Bind(id, f.nodes[*init].ty),
                    Visit::Node(*init),
                ]);
                f.nodes[*body].ty
            }
            Op::If(c, a, b) => {
                expect(f, *c, &[Type::Bool], "T_CONDITION")?;
                expect(f, *b, &[f.nodes[*a].ty], "T_BRANCH")?;
                f.nodes[*a].ty
            }
            Op::Seq(a, b) => {
                expect(f, *a, &[Type::Unit], "T_SEQUENCE")?;
                f.nodes[*b].ty
            }
            Op::Print(a) => {
                expect(f, *a, &[Type::Int, Type::Bool, Type::Str], "T_OPERAND")?;
                Type::Unit
            }
            Op::Unary(op, a) => {
                let ty = match op {
                    Unary::Neg => Type::Int,
                    Unary::Not => Type::Bool,
                };
                expect(f, *a, &[ty], "T_OPERAND")?;
                ty
            }
            Op::Binary(op, a, b) => binary_type(f, *op, *a, *b)?,
        };
        expect(f, i, &[ty], "T_ANNOTATION")?;
        if !matches!(op, Op::Let(..)) {
            work.extend(op.children().rev().map(Visit::Node));
        }
    }
    expect(f, f.root, &[f.result], "T_RESULT")
}

fn binary_type(f: &Function, op: Binary, a: NodeId, b: NodeId) -> Checked<Type> {
    use Binary::*;
    let (operand, result) = match op {
        Add | Sub | Mul | Div | Rem => (Type::Int, Type::Int),
        Lt | Le | Gt | Ge => (Type::Int, Type::Bool),
        And | Or => (Type::Bool, Type::Bool),
        Eq | Ne => {
            expect(f, a, &[Type::Int, Type::Bool, Type::Str], "T_OPERAND")?;
            (f.nodes[a].ty, Type::Bool)
        }
    };
    expect(f, a, &[operand], "T_OPERAND")?;
    expect(f, b, &[operand], "T_OPERAND")?;
    Ok(result)
}
