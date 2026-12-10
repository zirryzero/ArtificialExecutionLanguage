//! exp17: compact data pipelines and explicitly retained immutable values.
mod plan;
use super::{DataError, MAX_BYTES, MAX_STAGES, Result, error, parse, pipeline, validate};
use serde_json::{Value as Json, json};
use std::collections::BTreeMap;

pub const VERSION: &str = "exp17@1-alpha";
pub const MAX_HANDLES: usize = 32;
pub const MAX_STORE_BYTES: usize = 262_144;

fn alias(op: &str) -> Option<&'static str> {
    Some(match op {
        "g" => "get",
        "t" => "set",
        "j" => "parse",
        "J" => "stringify",
        "s" => "select",
        "f" => "filter",
        "o" => "sort",
        "+" => "sum",
        "m" => "min",
        "M" => "max",
        "#" => "count",
        "I" => "ints",
        "S" => "sum_by",
        "C" => "count_by",
        "L" => "min_by",
        "H" => "max_by",
        "x" => "split",
        "k" => "join",
        "r" => "replace",
        "?" => "contains",
        "l" => "length",
        "a" => "assert",
        "e" => "exists",
        _ => return None,
    })
}

// A JSON string may contain semicolons and escaped quotes. Only delimiters
// outside strings are significant. The JSON parser validates each field.
fn fields(source: &str) -> Result<Vec<&str>> {
    let mut parts = Vec::new();
    let mut start = 0;
    let mut quoted = false;
    let mut escaped = false;
    for (i, b) in source.bytes().enumerate() {
        if quoted {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                quoted = false;
            }
        } else if b == b'"' {
            quoted = true;
        } else if b == b';' {
            if parts.len() >= MAX_STAGES {
                return Err(error("D_LIMIT"));
            }
            parts.push(&source[start..i]);
            start = i + 1;
        }
    }
    if quoted {
        return Err(error("D_JSON"));
    }
    parts.push(&source[start..]);
    Ok(parts)
}

fn handle(raw: &str) -> Result<u32> {
    let id: u32 = raw.parse().map_err(|_| error("D_HANDLE"))?;
    if id == 0 || id.to_string() != raw {
        return Err(error("D_HANDLE"));
    }
    Ok(id)
}

#[derive(Debug)]
struct Stored {
    value: Json,
    bytes: usize,
}

/// One process-local store. Handles are immutable and never recycled, even
/// after clear. An unsuccessful command does not publish a new handle.
#[derive(Debug)]
pub struct DataSession {
    entries: BTreeMap<u32, Stored>,
    next: u32,
    bytes: usize,
    plan: plan::PlanState,
}

impl Default for DataSession {
    fn default() -> Self {
        Self {
            entries: BTreeMap::new(),
            next: 1,
            bytes: 0,
            plan: plan::PlanState::default(),
        }
    }
}

impl DataSession {
    pub fn new() -> Self {
        Self::default()
    }

    /// Retain an explicitly supplied host snapshot, using the normal data bounds.
    pub fn retain_json(&mut self, source: &str) -> Result<Json> {
        self.store(parse(source)?)
    }

    /// Parse a bounded CSV snapshot; cells are strings, not inferred numbers.
    pub fn retain_csv(&mut self, source: &str) -> Result<Json> {
        self.store(super::csv::parse_csv(source)?)
    }

    fn store(&mut self, value: Json) -> Result<Json> {
        validate(&value)?;
        let bytes = value.to_string().len();
        if self.entries.len() >= MAX_HANDLES || bytes > MAX_STORE_BYTES - self.bytes {
            return Err(error("D_STORE_LIMIT"));
        }
        let id = self.next;
        let next = id.checked_add(1).ok_or_else(|| error("D_STORE_LIMIT"))?;
        self.entries.insert(id, Stored { value, bytes });
        self.next = next;
        self.bytes += bytes;
        Ok(json!(id))
    }

    fn evaluate(&self, request: &str) -> Result<Json> {
        let parts = fields(request)?;
        let (input, stages) = parts.split_first().ok_or_else(|| error("D_COMMAND"))?;
        let input = input.trim_ascii();
        let initial = if let Some(raw) = input.strip_prefix('@') {
            self.entries
                .get(&handle(raw)?)
                .ok_or_else(|| error("D_HANDLE"))?
                .value
                .clone()
        } else {
            parse(input)?
        };
        let mut decoded = Vec::new();
        for (index, raw) in stages.iter().enumerate() {
            let stage = (|| {
                let raw = raw.trim_ascii();
                let (op, args) = raw.split_once(' ').unwrap_or((raw, ""));
                let op = alias(op).ok_or_else(|| error("D_OPERATION"))?;
                let args = parse(&format!("[{args}]"))?;
                let mut stage = vec![json!(op)];
                stage.extend(
                    args.as_array()
                        .ok_or_else(|| error("D_ARITY"))?
                        .iter()
                        .cloned(),
                );
                Ok(Json::Array(stage))
            })()
            .map_err(|mut e: DataError| {
                e.stage = Some(index);
                e
            })?;
            decoded.push(stage);
        }
        // Same whole-pipeline logical value limits as the original API,
        // including expansion of a stored input. No alternate evaluator.
        let args = Json::Array(vec![initial, Json::Array(decoded)]);
        validate(&args)?;
        pipeline(args.as_array().expect("array constructed above"))
    }

    pub fn execute(&mut self, request: &str) -> Result<Json> {
        if request.len() > MAX_BYTES {
            return Err(error("D_LIMIT"));
        }
        let request = request.trim_ascii();
        if let Some(result) = self.plan_command(request) {
            return result;
        }
        if request == "v" {
            return Ok(json!(VERSION));
        }
        if request == "clear" {
            self.entries.clear();
            self.bytes = 0;
            self.plan.invalidate_cache();
            return Ok(Json::Null);
        }
        if let Some(raw) = request.strip_prefix("put ") {
            return self.store(parse(raw)?);
        }
        if let Some(raw) = request.strip_prefix("save ") {
            let value = self.evaluate(raw)?;
            return self.store(value);
        }
        if let Some(raw) = request.strip_prefix("drop ") {
            let id = handle(raw)?;
            let entry = self.entries.remove(&id).ok_or_else(|| error("D_HANDLE"))?;
            self.bytes -= entry.bytes;
            self.plan.invalidate_input(id);
            return Ok(Json::Null);
        }
        self.evaluate(request)
    }

    /// One line: = followed by a JSON value, or !CODE[:zero-based-stage].
    /// The caller owns transport framing and selects compact mode explicitly.
    pub fn reply(&mut self, request: &str) -> String {
        match self.execute(request) {
            Ok(value) => format!("={value}"),
            Err(e) => match e.stage {
                Some(stage) => format!("!{}:{stage}", e.code),
                None => format!("!{}", e.code),
            },
        }
    }
}
