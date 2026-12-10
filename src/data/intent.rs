//! exp23: fused, pure conditional aggregates over existing JSON values.
use super::{Result, error, get, integer, list, pointer};
use serde_json::{Value as Json, json};

pub(super) fn aggregate(op: &str, args: &[Json]) -> Result<Json> {
    let (rows, predicate, expected, field) = match (op, args) {
        ("count_by", [rows, predicate, expected]) => (rows, predicate, expected, None),
        ("sum_by" | "min_by" | "max_by", [rows, predicate, expected, field]) => {
            (rows, predicate, expected, Some(pointer(field)?))
        }
        _ => return Err(error("D_ARITY")),
    };
    let predicate = pointer(predicate)?;
    let mut result: Option<i64> = None;
    let mut count = 0i64;
    for row in list(rows)? {
        if get(row, predicate)? != expected {
            continue;
        }
        count += 1;
        if let Some(field) = field {
            let n = integer(get(row, field)?)?;
            result = Some(match op {
                "sum_by" => result
                    .unwrap_or(0)
                    .checked_add(n)
                    .ok_or_else(|| error("D_OVERFLOW"))?,
                "min_by" => result.map_or(n, |old| old.min(n)),
                "max_by" => result.map_or(n, |old| old.max(n)),
                _ => unreachable!(),
            });
        }
    }
    Ok(json!(match op {
        "count_by" => count,
        "sum_by" => result.unwrap_or(0),
        _ => result.ok_or_else(|| error("D_EMPTY"))?,
    }))
}
