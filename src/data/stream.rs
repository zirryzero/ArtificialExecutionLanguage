//! exp20: bounded streaming CSV conditional aggregates. No host path access.
use super::{DataError, MAX_BYTES, Result, error};
use std::{
    collections::BTreeSet,
    io::{BufRead, Read},
};

pub const VERSION: &str = "exp20@1-alpha";
pub const MAX_FILE_BYTES: u64 = 1_000_000_000;
const MAX_COLUMNS: usize = 256;

#[derive(Clone, Copy, PartialEq, Eq)]
enum State {
    Start,
    Plain,
    Quoted,
    Closed,
}

struct Records<R> {
    reader: R,
    bytes: u64,
    first: bool,
}

impl<R: BufRead> Records<R> {
    fn record(&mut self) -> Result<Option<Vec<String>>> {
        let mut row = Vec::new();
        let mut cell = Vec::new();
        let mut state = State::Start;
        let mut record_bytes = 0;
        let mut line = Vec::new();
        let mut pending_cr = false;
        loop {
            line.clear();
            let remaining = (MAX_BYTES - record_bytes + 1) as u64;
            let n = (&mut self.reader)
                .take(remaining)
                .read_until(b'\n', &mut line)
                .map_err(|_| error("D_IO"))?;
            if n == 0 {
                if record_bytes == 0 {
                    return Ok(None);
                }
                if state == State::Quoted || pending_cr {
                    return Err(error("D_CSV"));
                }
                push_cell(&mut row, cell)?;
                return Ok(Some(row));
            }
            record_bytes += n;
            self.bytes += n as u64;
            if record_bytes > MAX_BYTES || self.bytes > MAX_FILE_BYTES {
                return Err(error("D_LIMIT"));
            }
            let bytes = if self.first {
                self.first = false;
                line.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(&line)
            } else {
                &line
            };
            for &b in bytes {
                if pending_cr {
                    if b != b'\n' {
                        return Err(error("D_CSV"));
                    }
                    push_cell(&mut row, cell)?;
                    return Ok(Some(row));
                }
                if state == State::Quoted {
                    if b == b'"' {
                        state = State::Closed;
                    } else {
                        cell.push(b);
                    }
                    continue;
                }
                if state == State::Closed && b == b'"' {
                    cell.push(b'"');
                    state = State::Quoted;
                    continue;
                }
                match b {
                    b',' => {
                        push_cell(&mut row, std::mem::take(&mut cell))?;
                        state = State::Start;
                    }
                    b'\n' => {
                        push_cell(&mut row, cell)?;
                        return Ok(Some(row));
                    }
                    b'\r' => pending_cr = true,
                    b'"' if state == State::Start => state = State::Quoted,
                    b'"' => return Err(error("D_CSV")),
                    _ if state == State::Closed => return Err(error("D_CSV")),
                    _ => {
                        cell.push(b);
                        state = State::Plain;
                    }
                }
            }
        }
    }
}

fn push_cell(row: &mut Vec<String>, cell: Vec<u8>) -> Result<()> {
    if row.len() >= MAX_COLUMNS {
        return Err(error("D_LIMIT"));
    }
    row.push(String::from_utf8(cell).map_err(|_| error("D_UTF8"))?);
    Ok(())
}

/// Query JSON [operation, filter column, expected string, amount column].
/// count takes only the first three entries. All records are validated,
/// including excluded records. No result is returned until EOF.
pub fn aggregate(reader: impl BufRead, query: &str) -> std::result::Result<i64, DataError> {
    let query = super::parse(query)?;
    let fields = super::list(&query)?;
    let (op, filter, expected, amount) = match fields {
        [op, filter, expected] if op == "count" => (op, filter, expected, None),
        [op, filter, expected, amount] if matches!(op.as_str(), Some("sum" | "min" | "max")) => {
            (op, filter, expected, Some(amount))
        }
        _ => return Err(error("D_ARITY")),
    };
    let op = super::text(op)?;
    let filter = super::text(filter)?;
    let expected = super::text(expected)?;
    let mut records = Records {
        reader,
        bytes: 0,
        first: true,
    };
    let header = records.record()?.ok_or_else(|| error("D_CSV_HEADER"))?;
    if header.iter().any(String::is_empty)
        || header.iter().collect::<BTreeSet<_>>().len() != header.len()
    {
        return Err(error("D_CSV_HEADER"));
    }
    let position = |name: &str| {
        header
            .iter()
            .position(|s| s == name)
            .ok_or_else(|| error("D_MISSING"))
    };
    let filter = position(filter)?;
    let amount = amount
        .map(|v| super::text(v).and_then(position))
        .transpose()?;
    let mut result: Option<i64> = None;
    let mut count = 0i64;
    while let Some(row) = records.record()? {
        if row.len() != header.len() {
            return Err(error("D_CSV_WIDTH"));
        }
        if row[filter] != expected {
            continue;
        }
        count += 1;
        if let Some(i) = amount {
            let raw = &row[i];
            let n: i64 = raw.parse().map_err(|_| error("D_INTEGER"))?;
            if n.to_string() != *raw {
                return Err(error("D_INTEGER"));
            }
            result = Some(match op {
                "sum" => result
                    .unwrap_or(0)
                    .checked_add(n)
                    .ok_or_else(|| error("D_OVERFLOW"))?,
                "min" => result.map_or(n, |old| old.min(n)),
                "max" => result.map_or(n, |old| old.max(n)),
                _ => unreachable!(),
            });
        }
    }
    match op {
        "count" => Ok(count),
        "sum" => Ok(result.unwrap_or(0)),
        _ => result.ok_or_else(|| error("D_EMPTY")),
    }
}
