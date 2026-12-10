use crate::*;
use serde_json::{Value as Json, json};

impl VerifiedModule {
    /// Canonical schema 1. Arena addresses and source maps are not serialized.
    pub fn canonical_json(&self) -> String {
        let functions: Vec<_> = self.functions().values().map(function).collect();
        let mut document = json!({"schema":1,"semantics":SEMANTIC_VERSION,"functions":functions});
        document.sort_all_objects();
        document.to_string()
    }
}
fn binding(id: &BindingId) -> Json {
    json!(["bind", id.function.0.as_ref(), id.name.as_ref()])
}

pub(crate) fn function(f: &Function) -> Json {
    let mut order = Vec::with_capacity(f.nodes.len());
    let mut number = vec![0; f.nodes.len()];
    let mut pending = vec![f.root];
    while let Some(i) = pending.pop() {
        number[i] = order.len();
        order.push(i);
        pending.extend(f.nodes[i].op.children().rev())
    }
    let nodes: Vec<_> = order
        .into_iter()
        .map(|i| {
            let n = &f.nodes[i];
            let payload = match &n.op {
                Op::Literal(v) => json!([
                    "literal",
                    match v {
                        Value::Bool(v) => json!(v),
                        Value::Int(v) => json!(v),
                        Value::Str(s) => json!(s.as_ref()),
                        Value::Unit => Json::Null,
                    }
                ]),
                Op::Ref(id) => json!(["ref", binding(id)]),
                Op::Call(id, _) => json!(["call", ["fn", id.0.as_ref()]]),
                Op::Let(id, ..) => json!(["let", binding(id)]),
                Op::Seq(..) => json!(["seq"]),
                Op::Print(_) => json!(["print"]),
                Op::If(..) => json!(["if"]),
                Op::Unary(op, _) => json!([match op {
                    Unary::Neg => "neg",
                    Unary::Not => "not",
                }]),
                Op::Binary(op, ..) => json!([match op {
                    Binary::Add => "add",
                    Binary::Sub => "sub",
                    Binary::Mul => "mul",
                    Binary::Div => "div",
                    Binary::Rem => "rem",
                    Binary::Eq => "eq",
                    Binary::Ne => "ne",
                    Binary::Lt => "lt",
                    Binary::Le => "le",
                    Binary::Gt => "gt",
                    Binary::Ge => "ge",
                    Binary::And => "and",
                    Binary::Or => "or",
                }]),
            };
            let children: Vec<_> = n.op.children().map(|c| number[c]).collect();
            json!([n.ty.name(), payload, children])
        })
        .collect();
    let params: Vec<_> = f
        .params
        .iter()
        .map(|(id, ty)| json!([binding(id), ty.name()]))
        .collect();
    json!({"id":["fn",f.id.0.as_ref()],"params":params,"result":f.result.name(),"nodes":nodes})
}
