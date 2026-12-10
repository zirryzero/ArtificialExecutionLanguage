//! Experimental compact, single-session agent protocol (exp15 alpha).
pub mod compact;
mod structural;
use crate::wire;
use axl::edit::{EditError, EditNodeId, EditSession, NodeChange, NodeKind, Patch};
use axl::{Binary, FunctionId, Profile, Unary, Value};
use serde_json::{Value as Json, json};

pub const VERSION: &str = "exp15@4-alpha";
pub const MAX_COMMAND_BYTES: usize = 65_536;

fn error(session: &EditSession, code: &str) -> Json {
    json!({"status":"error","code":code,"rev":session.revision().to_string()})
}

fn edit_error(session: &EditSession, error: EditError) -> Json {
    let mut reply = self::error(session, error.code());
    if let EditError::Verification { node, diagnostic } = error {
        reply["node"] = json!(node.map(|id| id.0));
        reply["diagnostic"] = diagnostic.to_json();
    }
    reply
}

fn success(session: &EditSession) -> Json {
    json!({"status":"ok","rev":session.revision().to_string()})
}

fn scalar(value: Value) -> Json {
    match value {
        Value::Int(n) => json!(n.to_string()),
        Value::Bool(v) => json!(v),
        Value::Str(s) => json!(s.as_ref()),
        Value::Unit => Json::Null,
    }
}

fn binary(value: &str) -> Option<Binary> {
    Some(match value {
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

fn binary_name(value: Binary) -> &'static str {
    match value {
        Binary::Add => "+",
        Binary::Sub => "-",
        Binary::Mul => "*",
        Binary::Div => "/",
        Binary::Rem => "%",
        Binary::Eq => "==",
        Binary::Ne => "!=",
        Binary::Lt => "<",
        Binary::Le => "<=",
        Binary::Gt => ">",
        Binary::Ge => ">=",
        Binary::And => "&&",
        Binary::Or => "||",
    }
}

fn unary_name(value: Unary) -> &'static str {
    match value {
        Unary::Neg => "neg",
        Unary::Not => "not",
    }
}

fn change(kind: NodeKind, payload: &str) -> Option<NodeChange> {
    match kind {
        NodeKind::Literal(_) => {
            let args = wire::arguments(&format!("[{payload}]"), 1).ok()?;
            let [value] = args.as_slice() else {
                return None;
            };
            Some(NodeChange::Literal(value.clone()))
        }
        NodeKind::Unary(_) => Some(NodeChange::Unary(match payload {
            "neg" => Unary::Neg,
            "not" => Unary::Not,
            _ => return None,
        })),
        NodeKind::Binary(_) => binary(payload).map(NodeChange::Binary),
        _ => None,
    }
}

/// Execute exactly one request. The caller owns the session and input boundary.
/// Commands use a mandatory base revision for every mutation. No command
/// grants filesystem, network, process or other external capabilities.
pub fn command(session: &mut EditSession, request: &str, profile: Profile) -> Json {
    if request.len() > MAX_COMMAND_BYTES {
        return error(session, "A_COMMAND_BYTES");
    }
    let request = request.trim_ascii();
    let mut words = request.splitn(4, ' ');
    match words.next().unwrap_or("") {
        "v" if request == "v" => {
            let mut reply = success(session);
            reply["protocol"] = json!(VERSION);
            reply["nodes"] = json!(session.node_count());
            reply["data_protocol"] = json!(axl::data::VERSION);
            reply["compact_data_protocol"] = json!(axl::data::compact::VERSION);
            reply["compact_edit_protocol"] = json!(compact::VERSION);
            reply["packed_v2"] = json!(crate::packed::VERSION_V2);
            reply["graph"] = json!(crate::graph::VERSION);
            reply["template"] = json!(crate::templates::VERSION);
            reply["modules"] = json!(crate::modules::VERSION);
            reply["context"] = json!(compact::CONTEXT_VERSION);
            reply
        }
        "d" => {
            let mut reply = axl::data::reply(request.strip_prefix("d ").unwrap_or(""));
            reply["rev"] = json!(session.revision().to_string());
            reply
        }
        "c" if request == "c" => {
            session.clear_cache();
            success(session)
        }
        "r" | "ri" if request == "r" || request == "ri" => {
            let incremental = (request == "ri").then(|| session.run_incremental(profile));
            let stats = incremental.as_ref().map(|result| result.stats);
            let out = incremental.map_or_else(|| session.module().run(profile), |r| r.outcome);
            let mut reply = wire::observation(&out);
            reply["rev"] = json!(session.revision().to_string());
            if let Some(stats) = stats {
                reply["cache"] = json!({
                    "hits":stats.hits.to_string(),
                    "misses":stats.misses.to_string(),
                    "evaluated_nodes":stats.evaluated_nodes.to_string(),
                    "reused_nodes":stats.reused_nodes.to_string(),
                    "entries":stats.entries
                });
            }
            if let Err(diagnostic) = &out.result {
                reply["node"] = json!(session.diagnostic_node(diagnostic).map(|id| id.0));
                reply["diagnostic"] = diagnostic.to_json();
            }
            reply
        }
        "f" => {
            let Some(name) = words.next() else {
                return error(session, "A_COMMAND");
            };
            if words.next().is_some() {
                return error(session, "A_COMMAND");
            }
            let Some(id) = session.root(&FunctionId::from(name)) else {
                return error(session, "A_FUNCTION");
            };
            let mut reply = success(session);
            reply["node"] = json!(id.0);
            reply
        }
        "i" => {
            let Some(id) = words.next().and_then(|x| x.parse::<usize>().ok()) else {
                return error(session, "A_COMMAND");
            };
            if words.next().is_some() {
                return error(session, "A_COMMAND");
            }
            let Some(view) = session.inspect(EditNodeId(id)) else {
                return error(session, "E_NODE");
            };
            let (kind, data) = match view.kind {
                NodeKind::Literal(v) => ("literal", scalar(v)),
                NodeKind::Ref(b) => ("ref", json!(b.name.as_ref())),
                NodeKind::Call(f) => ("call", json!(f.0.as_ref())),
                NodeKind::Let(b) => ("let", json!(b.name.as_ref())),
                NodeKind::If => ("if", Json::Null),
                NodeKind::Seq => ("seq", Json::Null),
                NodeKind::Print => ("print", Json::Null),
                NodeKind::Unary(op) => ("unary", json!(unary_name(op))),
                NodeKind::Binary(op) => ("binary", json!(binary_name(op))),
            };
            json!({"status":"ok","rev":session.revision().to_string(),
                "id":id,"fn":view.function.0.as_ref(),"type":view.ty.name(),
                "kind":kind,"data":data,"children":view.children.iter().map(|n|n.0).collect::<Vec<_>>()})
        }
        "p" => {
            let (Some(rev), Some(id), Some(payload)) = (
                words.next().and_then(|x| x.parse::<u64>().ok()),
                words.next().and_then(|x| x.parse::<usize>().ok()),
                words.next(),
            ) else {
                return error(session, "A_COMMAND");
            };
            if rev != session.revision() {
                return error(session, "E_STALE");
            }
            let node = EditNodeId(id);
            let Some(view) = session.inspect(node) else {
                return error(session, "E_NODE");
            };
            let Some(change) = change(view.kind, payload) else {
                return error(session, "A_PAYLOAD");
            };
            match session.apply(rev, &[Patch { node, change }]) {
                Ok(_) => success(session),
                Err(e) => edit_error(session, e),
            }
        }
        "rep" | "ins" | "del" | "dep" => structural::command(session, request),
        "u" => {
            let Some(rev) = words.next().and_then(|x| x.parse::<u64>().ok()) else {
                return error(session, "A_COMMAND");
            };
            if words.next().is_some() {
                return error(session, "A_COMMAND");
            }
            match session.rollback(rev) {
                Ok(_) => success(session),
                Err(e) => edit_error(session, e),
            }
        }
        _ => error(session, "A_COMMAND"),
    }
}
