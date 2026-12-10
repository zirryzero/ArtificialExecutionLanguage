//! Opt-in compact semantic editing wire; all mutations delegate to exp15.
use super::{MAX_COMMAND_BYTES, command as legacy};
use axl::{
    FunctionId, Profile,
    edit::{EditNodeId, EditSession, NodeKind},
};
use serde_json::{Value as Json, json};

pub const VERSION: &str = "exp18@1-alpha";
pub const CONTEXT_VERSION: &str = "exp24@1-alpha";
const MAX_PATH: usize = 48;

fn error(code: &str) -> String {
    format!("!{code}")
}

fn success(value: Json) -> String {
    format!("={value}")
}

fn node_id(session: &EditSession, name: &str, path: &str) -> Option<EditNodeId> {
    let mut id = session.root(&FunctionId::from(name))?;
    if path == "-" {
        return Some(id);
    }
    for (depth, part) in path.split('.').enumerate() {
        if depth >= MAX_PATH || part.is_empty() || part.len() > 3 {
            return None;
        }
        let index: usize = part.parse().ok()?;
        if index.to_string() != part {
            return None;
        }
        id = *session.inspect(id)?.children.get(index)?;
    }
    Some(id)
}

fn inspect(session: &mut EditSession, id: EditNodeId, profile: Profile) -> String {
    let r = legacy(session, &format!("i {}", id.0), profile);
    if r["status"] != "ok" {
        return error(r["code"].as_str().unwrap_or("A_COMMAND"));
    }
    let kind = match r["kind"].as_str() {
        Some("literal") => "l",
        Some("ref") => "r",
        Some("call") => "c",
        Some("let") => "b",
        Some("if") => "?",
        Some("seq") => "s",
        Some("print") => "p",
        Some("unary") => "u",
        Some("binary") => "o",
        _ => return error("A_COMMAND"),
    };
    let ty = match r["type"].as_str() {
        Some("int") => "i",
        Some("bool") => "b",
        Some("str") => "s",
        Some("unit") => "u",
        _ => return error("A_COMMAND"),
    };
    success(json!([id.0, ty, kind, r["data"], r["children"]]))
}

fn find_literal(session: &EditSession, raw: &str) -> String {
    let mut fields = raw.splitn(3, ' ');
    let (Some(rev), Some(name), Some(payload)) = (fields.next(), fields.next(), fields.next())
    else {
        return error("A_COMMAND");
    };
    if rev.parse::<u64>().ok() != Some(session.revision()) {
        return error("E_STALE");
    }
    let Ok(args) = crate::wire::arguments(&format!("[{payload}]"), 1) else {
        return error("A_PAYLOAD");
    };
    let [value] = args.as_slice() else {
        return error("A_PAYLOAD");
    };
    let Some(root) = session.root(&FunctionId::from(name)) else {
        return error("A_FUNCTION");
    };
    let mut work = vec![root];
    let mut found = None;
    let mut visited = 0;
    while let Some(id) = work.pop() {
        visited += 1;
        if visited > 50_000 {
            return error("E_NODE_LIMIT");
        }
        let Some(view) = session.inspect(id) else {
            return error("E_NODE");
        };
        if matches!(view.kind, NodeKind::Literal(ref v) if v == value) {
            if found.is_some() {
                return error("E_AMBIGUOUS");
            }
            found = Some(id);
        }
        work.extend(view.children);
    }
    match found {
        Some(id) => success(json!(id.0)),
        None => error("E_NODE"),
    }
}

// Read-only bounded breadth-first context. No hidden model or semantic guesswork.
fn context(session: &mut EditSession, raw: &str, profile: Profile) -> String {
    let parts: Vec<_> = raw.split_ascii_whitespace().collect();
    let [rev, id, depth, count] = parts.as_slice() else {
        return error("A_COMMAND");
    };
    if rev.parse::<u64>().ok() != Some(session.revision()) {
        return error("E_STALE");
    }
    let (Ok(id), Ok(depth), Ok(count)) = (
        id.parse::<usize>(),
        depth.parse::<usize>(),
        count.parse::<usize>(),
    ) else {
        return error("A_COMMAND");
    };
    if depth > 8 || count == 0 || count > 64 {
        return error("E_CONTEXT_LIMIT");
    }
    if session.inspect(EditNodeId(id)).is_none() {
        return error("E_NODE");
    }
    let mut queue = std::collections::VecDeque::from([(EditNodeId(id), 0usize)]);
    let mut rows = Vec::new();
    let mut truncated = false;
    while let Some((id, level)) = queue.pop_front() {
        if rows.len() == count {
            truncated = true;
            break;
        }
        let view = session.inspect(id).expect("verified occurrence");
        let row = inspect(session, id, profile);
        let Ok(value) = serde_json::from_str::<Json>(row.strip_prefix('=').unwrap_or("")) else {
            return error("A_COMMAND");
        };
        rows.push(value);
        // Reserve room for revision and truncation flag; budget is UTF-8 bytes.
        if success(json!([session.revision().to_string(), true, rows])).len() > 4096 {
            rows.pop();
            truncated = true;
            break;
        }
        if level < depth {
            queue.extend(view.children.into_iter().map(|id| (id, level + 1)));
        } else if !view.children.is_empty() {
            truncated = true;
        }
    }
    success(json!([session.revision().to_string(), truncated, rows]))
}

fn mutation(session: &mut EditSession, request: &str, profile: Profile) -> String {
    let r = legacy(session, request, profile);
    if r["status"] == "ok" {
        // Revision stays a decimal string, avoiding JSON numeric precision loss.
        return success(r["rev"].clone());
    }
    // Compact errors preserve the machine code. Verification diagnostics can
    // still be obtained by issuing the equivalent original command.
    error(r["code"].as_str().unwrap_or("A_COMMAND"))
}

/// x v, x i ID, x at NAME PATH, x p REV ID PAYLOAD, x pa REV NAME PATH PAYLOAD.
/// A path is '-' (root) or dot-separated zero-based child indices.
/// The path is interpreted only against the specified current revision.
pub fn command(session: &mut EditSession, request: &str, profile: Profile) -> String {
    if request.len() > MAX_COMMAND_BYTES {
        return error("A_COMMAND_BYTES");
    }
    let Some(body) = request.trim_ascii().strip_prefix("x ") else {
        return error("A_COMMAND");
    };
    if body == "v" {
        return success(json!([
            VERSION,
            session.revision().to_string(),
            session.node_count()
        ]));
    }
    if let Some(raw) = body.strip_prefix("ctx ") {
        return context(session, raw, profile);
    }
    if let Some(raw) = body.strip_prefix("find ") {
        return find_literal(session, raw);
    }
    if let Some(raw) = body.strip_prefix("i ") {
        return match raw.parse::<usize>() {
            Ok(id) => inspect(session, EditNodeId(id), profile),
            Err(_) => error("A_COMMAND"),
        };
    }
    if let Some(raw) = body.strip_prefix("at ") {
        let Some((name, path)) = raw.split_once(' ') else {
            return error("A_COMMAND");
        };
        return match node_id(session, name, path) {
            Some(id) => inspect(session, id, profile),
            None => error("E_PATH"),
        };
    }
    if body.starts_with("p ") || body.starts_with("u ") {
        return mutation(session, body, profile);
    }
    if let Some(raw) = body.strip_prefix("pa ") {
        let mut parts = raw.splitn(4, ' ');
        let (Some(rev), Some(name), Some(path), Some(payload)) =
            (parts.next(), parts.next(), parts.next(), parts.next())
        else {
            return error("A_COMMAND");
        };
        if rev.parse::<u64>().ok() != Some(session.revision()) {
            return error("E_STALE");
        }
        let Some(id) = node_id(session, name, path) else {
            return error("E_PATH");
        };
        return mutation(session, &format!("p {rev} {} {payload}", id.0), profile);
    }
    error("A_COMMAND")
}
