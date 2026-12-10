//! Compact structural fragments. Parsing is bounded and verification is independent.
use super::{binary, edit_error, error, success};
use crate::wire;
use axl::edit::{EditNodeId, EditSession, Fragment, FragmentNode};
use axl::{Binary, Node, Op, Type, Unary};
use serde_json::{Value as Json, json};

const MAX_DEPTH: usize = 32;
const MAX_NODES: usize = 1024;

struct Parser<'a> {
    rest: &'a str,
    nodes: Vec<FragmentNode>,
    session: &'a EditSession,
}

impl<'a> Parser<'a> {
    // JSON strings may contain spaces and escaped quotes. All other tokens
    // are whitespace-delimited. No heuristic splitting of adjacent operands.
    fn token(&mut self) -> Option<&'a str> {
        let s = self
            .rest
            .trim_start_matches(|c: char| c.is_ascii_whitespace());
        if s.is_empty() {
            return None;
        }
        let end = if s.starts_with('"') {
            let mut escaped = false;
            let mut end = None;
            for (i, c) in s.char_indices().skip(1) {
                if escaped {
                    escaped = false;
                } else if c == '\\' {
                    escaped = true;
                } else if c == '"' {
                    end = Some(i + 1);
                    break;
                }
            }
            let end = end?;
            if s[end..]
                .chars()
                .next()
                .is_some_and(|c| !c.is_ascii_whitespace())
            {
                return None;
            }
            end
        } else {
            s.find(|c: char| c.is_ascii_whitespace()).unwrap_or(s.len())
        };
        self.rest = &s[end..];
        Some(&s[..end])
    }

    fn expr(&mut self, depth: usize) -> Option<(usize, Type)> {
        if depth > MAX_DEPTH || self.nodes.len() >= MAX_NODES {
            return None;
        }
        let token = self.token()?;
        let (node, ty) = if let Some(id) = token.strip_prefix('@') {
            let id = EditNodeId(id.parse().ok()?);
            let ty = self.session.inspect(id)?.ty;
            (FragmentNode::Keep(id), ty)
        } else {
            let (op, ty) = if let Some(op) = binary(token) {
                let (a, _) = self.expr(depth + 1)?;
                let (b, _) = self.expr(depth + 1)?;
                let ty = match op {
                    Binary::Add | Binary::Sub | Binary::Mul | Binary::Div | Binary::Rem => {
                        Type::Int
                    }
                    _ => Type::Bool,
                };
                (Op::Binary(op, a, b), ty)
            } else {
                match token {
                    "neg" | "not" => {
                        let (a, _) = self.expr(depth + 1)?;
                        if token == "neg" {
                            (Op::Unary(Unary::Neg, a), Type::Int)
                        } else {
                            (Op::Unary(Unary::Not, a), Type::Bool)
                        }
                    }
                    "?" => {
                        let (c, _) = self.expr(depth + 1)?;
                        let (a, ty) = self.expr(depth + 1)?;
                        let (b, _) = self.expr(depth + 1)?;
                        (Op::If(c, a, b), ty)
                    }
                    "s" => {
                        let (a, _) = self.expr(depth + 1)?;
                        let (b, ty) = self.expr(depth + 1)?;
                        (Op::Seq(a, b), ty)
                    }
                    "p" => {
                        let (a, _) = self.expr(depth + 1)?;
                        (Op::Print(a), Type::Unit)
                    }
                    _ => {
                        let args = wire::arguments(&format!("[{token}]"), 1).ok()?;
                        let [value] = args.as_slice() else {
                            return None;
                        };
                        (Op::Literal(value.clone()), value.ty())
                    }
                }
            };
            (FragmentNode::Fresh(Node { op, ty }), ty)
        };
        if self.nodes.len() >= MAX_NODES {
            return None;
        }
        let index = self.nodes.len();
        self.nodes.push(node);
        Some((index, ty))
    }
}

fn fragment(session: &EditSession, payload: &str) -> Option<Fragment> {
    let mut parser = Parser {
        rest: payload,
        nodes: Vec::new(),
        session,
    };
    let (root, _) = parser.expr(1)?;
    if !parser.rest.trim_ascii().is_empty() {
        return None;
    }
    Some(Fragment {
        nodes: parser.nodes,
        root,
    })
}

pub(super) fn command(session: &mut EditSession, request: &str) -> Json {
    let mut fields = request.splitn(4, ' ');
    let op = fields.next().unwrap_or("");
    if op == "dep" {
        let Some(id) = fields.next().and_then(|s| s.parse::<usize>().ok()) else {
            return error(session, "A_COMMAND");
        };
        if fields.next().is_some() {
            return error(session, "A_COMMAND");
        }
        let Some(deps) = session.dependencies(EditNodeId(id)) else {
            return error(session, "E_NODE");
        };
        let mut reply = success(session);
        reply["ancestors"] = json!(deps.ancestors.iter().map(|id| id.0).collect::<Vec<_>>());
        reply["callers"] = json!(
            deps.callers
                .iter()
                .map(|f| f.0.as_ref())
                .collect::<Vec<_>>()
        );
        return reply;
    }
    let (Some(rev), Some(id), Some(payload)) = (
        fields.next().and_then(|s| s.parse::<u64>().ok()),
        fields.next().and_then(|s| s.parse::<usize>().ok()),
        fields.next(),
    ) else {
        return error(session, "A_COMMAND");
    };
    if rev != session.revision() {
        return error(session, "E_STALE");
    }
    let target = EditNodeId(id);
    let Some(view) = session.inspect(target) else {
        return error(session, "E_NODE");
    };
    let replacement = if op == "del" {
        let Ok(child) = payload.parse::<usize>() else {
            return error(session, "A_PAYLOAD");
        };
        let child = EditNodeId(child);
        if !view.children.contains(&child) {
            return error(session, "E_REUSE");
        }
        Fragment {
            nodes: vec![FragmentNode::Keep(child)],
            root: 0,
        }
    } else {
        let Some(replacement) = fragment(session, payload) else {
            return error(session, "A_PAYLOAD");
        };
        if op == "ins"
            && (!matches!(&replacement.nodes[replacement.root], FragmentNode::Fresh(_))
                || !replacement
                    .nodes
                    .iter()
                    .any(|n| matches!(n, FragmentNode::Keep(id) if *id == target)))
        {
            return error(session, "E_REUSE");
        }
        replacement
    };
    match session.replace_subtree(rev, target, &replacement) {
        Ok((_, root)) => {
            let mut reply = success(session);
            reply["node"] = json!(root.0);
            reply
        }
        Err(e) => edit_error(session, e),
    }
}
