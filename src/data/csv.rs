//! Strict bounded comma-separated records with a unique nonempty header.
//! All cells remain strings, including numeric-looking cells.
use super::{MAX_BYTES, MAX_NODES, Result, error, validate};
use serde_json::{Map, Value as Json};
use std::collections::BTreeSet;

#[derive(Clone, Copy, PartialEq, Eq)]
enum State {
    Start,
    Plain,
    Quoted,
    Closed,
}

pub(super) fn parse_csv(source: &str) -> Result<Json> {
    if source.len() > MAX_BYTES {
        return Err(error("D_LIMIT"));
    }
    let source = source.strip_prefix('\u{feff}').unwrap_or(source);
    let mut state = State::Start;
    let mut cell = String::new();
    let mut row = Vec::new();
    let mut rows = Vec::new();
    let mut cells = 0usize;
    let mut chars = source.chars().peekable();
    let mut pending = false;
    while let Some(c) = chars.next() {
        pending = true;
        if state == State::Quoted {
            if c == '"' {
                state = State::Closed;
            } else {
                cell.push(c);
            }
            continue;
        }
        if state == State::Closed && c == '"' {
            cell.push('"');
            state = State::Quoted;
            continue;
        }
        if c == ',' || c == '\n' || c == '\r' {
            cells += 1;
            if cells > MAX_NODES {
                return Err(error("D_LIMIT"));
            }
            row.push(std::mem::take(&mut cell));
            state = State::Start;
            if c != ',' {
                if c == '\r' && chars.next() != Some('\n') {
                    return Err(error("D_CSV"));
                }
                rows.push(std::mem::take(&mut row));
                pending = false;
            }
            continue;
        }
        match (state, c) {
            (State::Start, '"') => state = State::Quoted,
            (State::Start | State::Plain, c) if c != '"' => {
                cell.push(c);
                state = State::Plain;
            }
            _ => return Err(error("D_CSV")),
        }
    }
    if state == State::Quoted {
        return Err(error("D_CSV"));
    }
    if pending {
        cells += 1;
        if cells > MAX_NODES {
            return Err(error("D_LIMIT"));
        }
        row.push(cell);
        rows.push(row);
    }
    let mut rows = rows.into_iter();
    let header = rows.next().ok_or_else(|| error("D_CSV_HEADER"))?;
    if header.iter().any(String::is_empty)
        || header.iter().collect::<BTreeSet<_>>().len() != header.len()
    {
        return Err(error("D_CSV_HEADER"));
    }
    let mut result = Vec::new();
    for row in rows {
        if row.len() != header.len() {
            return Err(error("D_CSV_WIDTH"));
        }
        let record: Map<String, Json> = header
            .iter()
            .cloned()
            .zip(row.into_iter().map(Json::String))
            .collect();
        result.push(Json::Object(record));
    }
    let value = Json::Array(result);
    validate(&value)?;
    Ok(value)
}
