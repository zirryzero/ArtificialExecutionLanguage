//! Pure, bounded native data microtasks. Independent of semantic core@1.
//! No host file access, network access, or arbitrary code evaluation.
pub mod compact;
mod csv;
mod intent;
pub mod stream;
use serde_json::{Value as Json, json};

pub const VERSION: &str = "axl-data@1-alpha";
pub const MAX_BYTES: usize = 65_536;
pub const MAX_NODES: usize = 8_192;
pub const MAX_DEPTH: usize = 32;
pub const MAX_STAGES: usize = 32;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct DataError {
    pub code: &'static str,
    /// Zero-based index of a failed pipeline stage, when applicable.
    pub stage: Option<usize>,
}

type Result<T> = std::result::Result<T, DataError>;

fn error(code: &'static str) -> DataError {
    DataError { code, stage: None }
}

fn validate(value: &Json) -> Result<()> {
    let mut pending = vec![(value, 1usize)];
    let mut count = 0;
    while let Some((value, depth)) = pending.pop() {
        count += 1;
        if count > MAX_NODES || depth > MAX_DEPTH {
            return Err(error("D_LIMIT"));
        }
        match value {
            Json::Array(items) => {
                if items.len() > MAX_NODES {
                    return Err(error("D_LIMIT"));
                }
                pending.extend(items.iter().map(|v| (v, depth + 1)));
            }
            Json::Object(fields) => {
                if fields.len() > MAX_NODES {
                    return Err(error("D_LIMIT"));
                }
                pending.extend(fields.values().map(|v| (v, depth + 1)));
            }
            Json::Number(n) if n.as_i64().is_none() => return Err(error("D_INTEGER")),
            Json::String(s) if s.len() > MAX_BYTES => return Err(error("D_LIMIT")),
            _ => {}
        }
    }
    // JSON quoting and escaping also count toward the byte budget.
    if value.to_string().len() > MAX_BYTES {
        return Err(error("D_LIMIT"));
    }
    Ok(())
}

fn parse(raw: &str) -> Result<Json> {
    if raw.len() > MAX_BYTES {
        return Err(error("D_LIMIT"));
    }
    let value: Json = serde_json::from_str(raw).map_err(|_| error("D_JSON"))?;
    validate(&value)?;
    Ok(value)
}

fn text(v: &Json) -> Result<&str> {
    v.as_str().ok_or_else(|| error("D_TYPE"))
}

fn list(v: &Json) -> Result<&[Json]> {
    v.as_array()
        .map(Vec::as_slice)
        .ok_or_else(|| error("D_TYPE"))
}

fn integer(v: &Json) -> Result<i64> {
    v.as_i64().ok_or_else(|| error("D_TYPE"))
}

fn decimal(v: &Json) -> Result<Json> {
    let raw = text(v)?;
    let n: i64 = raw.parse().map_err(|_| error("D_INTEGER"))?;
    if n.to_string() != raw {
        return Err(error("D_INTEGER"));
    }
    Ok(json!(n))
}

fn pointer(v: &Json) -> Result<&str> {
    let s = text(v)?;
    if s.len() > 1024 {
        return Err(error("D_LIMIT"));
    }
    if !s.is_empty() && !s.starts_with('/') {
        return Err(error("D_PATH"));
    }
    let mut bytes = s.bytes();
    while let Some(b) = bytes.next() {
        if b == b'~' && !matches!(bytes.next(), Some(b'0' | b'1')) {
            return Err(error("D_PATH"));
        }
    }
    Ok(s)
}

fn get<'a>(v: &'a Json, path: &str) -> Result<&'a Json> {
    v.pointer(path).ok_or_else(|| error("D_MISSING"))
}

fn append(out: &mut String, s: &str) -> Result<()> {
    if s.len() > MAX_BYTES - out.len() {
        return Err(error("D_LIMIT"));
    }
    out.push_str(s);
    Ok(())
}

fn nonempty(v: &Json) -> Result<&str> {
    let s = text(v)?;
    if s.is_empty() {
        return Err(error("D_EMPTY"));
    }
    Ok(s)
}

fn apply(op: &str, args: &[Json]) -> Result<Json> {
    let value = match (op, args) {
        ("sum_by" | "count_by" | "min_by" | "max_by", _) => intent::aggregate(op, args)?,
        ("parse" | "json.parse", [v]) => parse(text(v)?)?,
        ("stringify" | "json.stringify", [v]) => Json::String(v.to_string()),
        ("get" | "json.get", [v, path]) => get(v, pointer(path)?)?.clone(),
        ("set" | "json.set", [v, path, replacement]) => {
            let path = pointer(path)?;
            let mut value = v.clone();
            *value.pointer_mut(path).ok_or_else(|| error("D_MISSING"))? = replacement.clone();
            value
        }
        ("select" | "list.select", [v, path]) => {
            let path = pointer(path)?;
            Json::Array(
                list(v)?
                    .iter()
                    .map(|item| get(item, path).cloned())
                    .collect::<Result<Vec<_>>>()?,
            )
        }
        ("filter" | "list.filter_eq", [v, path, expected]) => {
            let path = pointer(path)?;
            let mut result = Vec::new();
            for item in list(v)? {
                if get(item, path)? == expected {
                    result.push(item.clone());
                }
            }
            Json::Array(result)
        }
        ("sort" | "list.sort", [v]) => {
            let mut values = list(v)?.iter().map(integer).collect::<Result<Vec<_>>>()?;
            values.sort_unstable();
            json!(values)
        }
        ("sum" | "list.sum", [v]) => {
            let mut total = 0i64;
            for item in list(v)? {
                total = total
                    .checked_add(integer(item)?)
                    .ok_or_else(|| error("D_OVERFLOW"))?;
            }
            json!(total)
        }
        ("min" | "list.min" | "max" | "list.max", [v]) => {
            let mut items = list(v)?.iter().map(integer);
            let mut result = items.next().ok_or_else(|| error("D_EMPTY"))??;
            for item in items {
                result = if matches!(op, "min" | "list.min") {
                    result.min(item?)
                } else {
                    result.max(item?)
                };
            }
            json!(result)
        }
        ("count" | "list.count", [v]) => json!(list(v)?.len()),
        ("ints" | "list.ints", [v]) => {
            Json::Array(list(v)?.iter().map(decimal).collect::<Result<Vec<_>>>()?)
        }
        ("split" | "text.split", [v, delimiter]) => {
            let delimiter = nonempty(delimiter)?;
            let mut result = Vec::new();
            for part in text(v)?.split(delimiter) {
                if result.len() >= MAX_NODES - 1 {
                    return Err(error("D_LIMIT"));
                }
                result.push(Json::String(part.to_owned()));
            }
            Json::Array(result)
        }
        ("join" | "text.join", [v, delimiter]) => {
            let delimiter = text(delimiter)?;
            let mut result = String::new();
            for (i, item) in list(v)?.iter().enumerate() {
                if i != 0 {
                    append(&mut result, delimiter)?;
                }
                append(&mut result, text(item)?)?;
            }
            Json::String(result)
        }
        ("replace" | "text.replace", [v, needle, replacement]) => {
            let needle = nonempty(needle)?;
            let replacement = text(replacement)?;
            let mut result = String::new();
            for (i, part) in text(v)?.split(needle).enumerate() {
                if i != 0 {
                    append(&mut result, replacement)?;
                }
                append(&mut result, part)?;
            }
            Json::String(result)
        }
        ("contains" | "text.contains", [v, needle]) => json!(text(v)?.contains(text(needle)?)),
        ("length" | "text.length", [v]) => json!(text(v)?.chars().count()),
        ("assert" | "assert.eq", [v, expected]) => {
            if v != expected {
                return Err(error("D_ASSERT"));
            }
            v.clone()
        }
        ("exists" | "assert.exists", [v, path]) => {
            get(v, pointer(path)?)?;
            v.clone()
        }
        _ => {
            return Err(error(if known(op) { "D_ARITY" } else { "D_OPERATION" }));
        }
    };
    validate(&value)?;
    Ok(value)
}

fn known(op: &str) -> bool {
    matches!(
        op,
        "sum_by"
            | "count_by"
            | "min_by"
            | "max_by"
            | "parse"
            | "json.parse"
            | "stringify"
            | "json.stringify"
            | "get"
            | "json.get"
            | "set"
            | "json.set"
            | "select"
            | "list.select"
            | "filter"
            | "list.filter_eq"
            | "sort"
            | "list.sort"
            | "sum"
            | "list.sum"
            | "min"
            | "list.min"
            | "max"
            | "list.max"
            | "count"
            | "list.count"
            | "ints"
            | "list.ints"
            | "split"
            | "text.split"
            | "join"
            | "text.join"
            | "replace"
            | "text.replace"
            | "contains"
            | "text.contains"
            | "length"
            | "text.length"
            | "assert"
            | "assert.eq"
            | "exists"
            | "assert.exists"
    )
}

fn pipeline(args: &[Json]) -> Result<Json> {
    let [initial, stages] = args else {
        return Err(error("D_ARITY"));
    };
    let stages = list(stages)?;
    if stages.len() > MAX_STAGES {
        return Err(error("D_LIMIT"));
    }
    let mut current = initial.clone();
    for (index, stage) in stages.iter().enumerate() {
        let result = (|| {
            let stage = list(stage)?;
            let (op, rest) = stage.split_first().ok_or_else(|| error("D_ARITY"))?;
            let mut args = Vec::with_capacity(rest.len() + 1);
            args.push(current);
            args.extend_from_slice(rest);
            apply(text(op)?, &args)
        })();
        current = result.map_err(|mut e| {
            e.stage = Some(index);
            e
        })?;
    }
    Ok(current)
}

/// Run one data operation or bounded pipeline. All arguments are explicit JSON
/// values; no operation has access to the editing session or host resources.
pub fn execute(request: &str) -> Result<Json> {
    if request.len() > MAX_BYTES {
        return Err(error("D_LIMIT"));
    }
    let (op, raw) = request
        .trim_ascii()
        .split_once(' ')
        .ok_or_else(|| error("D_COMMAND"))?;
    let args = parse(raw)?;
    let args = list(&args)?;
    if op == "pipe" {
        pipeline(args)
    } else {
        apply(op, args)
    }
}

/// JSONL observation for agents. Integer values are exact JSON i64 numbers;
/// consumers must use lossless parsing for integers outside JavaScript's safe range.
pub fn reply(request: &str) -> Json {
    match execute(request) {
        Ok(value) => json!({"schema":1,"protocol":VERSION,"status":"ok","value":value}),
        Err(e) => {
            json!({"schema":1,"protocol":VERSION,"status":"error","code":e.code,"stage":e.stage})
        }
    }
}
