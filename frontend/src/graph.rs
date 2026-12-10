//! exp14: explicit typed occurrence tables, directly lowered to semantic IR.
use crate::{Error, Frontend, Limits, MAX_DEPTH, Result};
use axl::{Binary, Function, FunctionId, Node, Op, Program, Type, Unary, Value, VerifiedModule};
use serde_json::Value as Json;

pub const VERSION: &str = "exp14@1-alpha";
pub struct Exp14;

fn fail(code: &'static str, message: &'static str) -> Error {
    Error::new("graph", code, None, message)
}

fn shape() -> Error {
    fail("G_SHAPE", "Invalid graph row or operand")
}

fn array(v: &Json) -> Result<&[Json]> {
    v.as_array().map(Vec::as_slice).ok_or_else(shape)
}

fn name(v: &Json) -> Result<&str> {
    let s = v.as_str().ok_or_else(shape)?;
    let mut bytes = s.bytes();
    if s.len() > 256
        || !bytes
            .next()
            .is_some_and(|b| b.is_ascii_alphabetic() || b == b'_')
        || !bytes.all(|b| b.is_ascii_alphanumeric() || b == b'_')
    {
        return Err(fail("G_NAME", "Invalid graph identifier"));
    }
    Ok(s)
}

fn ty(v: &Json) -> Result<Type> {
    match v.as_str() {
        Some("i") => Ok(Type::Int),
        Some("b") => Ok(Type::Bool),
        Some("s") => Ok(Type::Str),
        Some("u") => Ok(Type::Unit),
        _ => Err(fail("G_TYPE", "Unknown type tag")),
    }
}

fn index(v: &Json) -> Result<usize> {
    v.as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .ok_or_else(shape)
}

fn literal(v: &Json, limits: Limits) -> Result<Value> {
    match v {
        Json::Null => Ok(Value::Unit),
        Json::Bool(b) => Ok(Value::Bool(*b)),
        Json::String(s) if s.len() <= limits.string_bytes => Ok(Value::Str(s.as_str().into())),
        Json::String(_) => Err(fail("F_STRING_BYTES", "Graph string exceeds limit")),
        Json::Number(n) => n.as_i64().map(Value::Int).ok_or_else(shape),
        _ => Err(shape()),
    }
}

fn binary(s: &str) -> Option<Binary> {
    Some(match s {
        "+" => Binary::Add,
        "-" => Binary::Sub,
        "*" => Binary::Mul,
        "/" => Binary::Div,
        "%" => Binary::Rem,
        "==" => Binary::Eq,
        "!=" => Binary::Ne,
        "<" => Binary::Lt,
        "<=" => Binary::Le,
        ">" => Binary::Gt,
        ">=" => Binary::Ge,
        "&&" => Binary::And,
        "||" => Binary::Or,
        _ => return None,
    })
}

fn decode(row: &Json, id: &FunctionId, limits: Limits) -> Result<Node> {
    let [tag, code, rest @ ..] = array(row)? else {
        return Err(shape());
    };
    let ty = ty(tag)?;
    let code = code.as_str().ok_or_else(shape)?;
    let op = match (code, rest) {
        ("l", [v]) => Op::Literal(literal(v, limits)?),
        ("r", [v]) => Op::Ref(id.binding(name(v)?)),
        ("c", [callee, args @ ..]) if args.len() <= limits.parameters => Op::Call(
            name(callee)?.into(),
            args.iter().map(index).collect::<Result<Vec<_>>>()?,
        ),
        ("b", [binding, a, b]) => Op::Let(id.binding(name(binding)?), index(a)?, index(b)?),
        ("?", [c, a, b]) => Op::If(index(c)?, index(a)?, index(b)?),
        ("s", [a, b]) => Op::Seq(index(a)?, index(b)?),
        ("p", [a]) => Op::Print(index(a)?),
        ("neg" | "not", [a]) => Op::Unary(
            if code == "neg" {
                Unary::Neg
            } else {
                Unary::Not
            },
            index(a)?,
        ),
        (s, [a, b]) if binary(s).is_some() => {
            Op::Binary(binary(s).expect("known operator"), index(a)?, index(b)?)
        }
        _ => return Err(shape()),
    };
    Ok(Node { ty, op })
}

fn children(op: &Op) -> Vec<usize> {
    match op {
        Op::Literal(_) | Op::Ref(_) => vec![],
        Op::Call(_, args) => args.clone(),
        Op::Let(_, a, b) | Op::Seq(a, b) | Op::Binary(_, a, b) => vec![*a, *b],
        Op::If(c, a, b) => vec![*c, *a, *b],
        Op::Print(a) | Op::Unary(_, a) => vec![*a],
    }
}

// Bound depth without recursion. The independent core verifier still rejects
// missing edges, cycles, shared occurrences, orphans and invalid types/scopes.
fn depth(f: &Function, max: usize) -> Result<()> {
    let mut seen = vec![false; f.nodes.len()];
    let mut work = vec![(f.root, 0)];
    while let Some((i, d)) = work.pop() {
        let Some(slot) = seen.get_mut(i) else {
            continue;
        };
        if *slot {
            continue;
        }
        *slot = true;
        if d > max {
            return Err(fail("F_DEPTH", "Graph expression depth exceeds limit"));
        }
        work.extend(children(&f.nodes[i].op).into_iter().map(|c| (c, d + 1)));
    }
    Ok(())
}

// JSON lexical budget: count punctuation and complete scalar tokens outside
// strings, before materializing the line. JSON validity is checked separately.
fn token_budget(text: &str, max: usize) -> Result<()> {
    let mut count = 0;
    let mut quoted = false;
    let mut escaped = false;
    let mut scalar = false;
    for b in text.bytes() {
        if quoted {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                quoted = false;
            }
            continue;
        }
        match b {
            b'"' => {
                quoted = true;
                scalar = false;
                count += 1;
            }
            b'[' | b']' | b'{' | b'}' | b',' | b':' => {
                scalar = false;
                count += 1;
            }
            b if b.is_ascii_whitespace() => scalar = false,
            _ if !scalar => {
                scalar = true;
                count += 1;
            }
            _ => {}
        }
        if count > max {
            return Err(fail("F_TOKENS", "Graph token limit exceeded"));
        }
    }
    Ok(())
}

pub fn compile(source: &[u8], limits: Limits) -> Result<VerifiedModule> {
    if limits.depth > MAX_DEPTH || limits.diagnostic_bytes < 128 {
        return Err(fail("F_LIMIT_CONFIG", "Invalid graph limit configuration"));
    }
    if source.len() > limits.source_bytes {
        return Err(fail("F_SOURCE_BYTES", "Graph source exceeds byte limit"));
    }
    let text = std::str::from_utf8(source).map_err(|_| fail("L_UTF8", "Invalid UTF-8"))?;
    token_budget(text, limits.tokens)?;
    let mut program = Program::default();
    let mut total = 0usize;
    for line in text.lines().filter(|s| !s.trim_ascii().is_empty()) {
        if program.0.len() >= limits.functions {
            return Err(fail("F_FUNCTIONS", "Graph function limit exceeded"));
        }
        let record: Json =
            serde_json::from_str(line).map_err(|_| fail("G_JSON", "Invalid graph JSON line"))?;
        let [id, params, result, root, nodes] = array(&record)? else {
            return Err(shape());
        };
        let mut f = Function::new(name(id)?, ty(result)?);
        let params = array(params)?;
        if params.len() > limits.parameters {
            return Err(fail("F_PARAMETERS", "Graph parameter limit exceeded"));
        }
        for p in params {
            let [id, t] = array(p)? else {
                return Err(shape());
            };
            f.parameter(name(id)?, ty(t)?);
        }
        let rows = array(nodes)?;
        total = total.checked_add(rows.len()).ok_or_else(shape)?;
        if total > limits.nodes {
            return Err(fail("F_NODES", "Graph node limit exceeded"));
        }
        for row in rows {
            f.nodes.push(decode(row, &f.id, limits)?);
        }
        f.root = index(root)?;
        depth(&f, limits.depth)?;
        program.0.push(f);
    }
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

impl Frontend for Exp14 {
    fn version(&self) -> &'static str {
        VERSION
    }
    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        if label.len() > 1024 {
            return Err(fail("F_SOURCE_LABEL", "Source label exceeds 1024 bytes"));
        }
        compile(source, limits)
    }
}
