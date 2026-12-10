//! exp19: bounded repetition of expression templates, then normal verification.
use crate::{Error, Exp05, Frontend, Limits, Result};
use axl::VerifiedModule;
use serde_json::Value;

pub const VERSION: &str = "exp19@1-alpha";
pub struct Exp19;

fn fail(code: &'static str) -> Error {
    Error::new(
        "template",
        code,
        None,
        "Invalid or oversized semantic template",
    )
}

fn append(out: &mut String, text: &str, cap: usize) -> Result<()> {
    if text.len() > cap.saturating_sub(out.len()) {
        return Err(fail("F_SOURCE_BYTES"));
    }
    out.push_str(text);
    Ok(())
}

fn sum_calls(out: &mut String, first: usize, end: usize, arg: i64, cap: usize) -> Result<()> {
    if end - first == 1 {
        return append(out, &format!("f{first:04}({arg})"), cap);
    }
    let mid = first + (end - first) / 2;
    append(out, "(", cap)?;
    sum_calls(out, first, mid, arg, cap)?;
    append(out, "+", cap)?;
    sum_calls(out, mid, end, arg, cap)?;
    append(out, ")", cap)
}

/// JSON [count,start,step,argument,body]. The body is exp05 with parameter a,
/// and two explicit substitutions: {i} (index) and {k} (start + step * index).
pub fn expand(source: &[u8], limits: Limits) -> Result<String> {
    if source.len() > limits.source_bytes {
        return Err(fail("F_SOURCE_BYTES"));
    }
    let data: Value = serde_json::from_slice(source).map_err(|_| fail("T_TEMPLATE"))?;
    let fields = data.as_array().ok_or_else(|| fail("T_TEMPLATE"))?;
    let [count, start, step, arg, body] = fields.as_slice() else {
        return Err(fail("T_TEMPLATE"));
    };
    let count = count
        .as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .ok_or_else(|| fail("T_TEMPLATE"))?;
    let start = start.as_i64().ok_or_else(|| fail("T_TEMPLATE"))?;
    let step = step.as_i64().ok_or_else(|| fail("T_TEMPLATE"))?;
    let arg = arg.as_i64().ok_or_else(|| fail("T_TEMPLATE"))?;
    let body = body.as_str().ok_or_else(|| fail("T_TEMPLATE"))?;
    if count == 0
        || count > 1023
        || count >= limits.functions
        || body.len() > 4096
        || body.contains(['\r', '\n', '"'])
        || body.is_empty()
    {
        return Err(fail("T_TEMPLATE"));
    }
    // Reject unknown placeholders, rather than expanding arbitrary macro text.
    let remaining = body.replace("{i}", "").replace("{k}", "");
    if remaining.contains(['{', '}']) {
        return Err(fail("T_TEMPLATE"));
    }
    let mut out = String::new();
    for i in 0..count {
        let k = step
            .checked_mul(i as i64)
            .and_then(|n| start.checked_add(n))
            .ok_or_else(|| fail("T_OVERFLOW"))?;
        let expr = body
            .replace("{i}", &format!("({i})"))
            .replace("{k}", &format!("({k})"));
        append(
            &mut out,
            &format!("f{i:04}(a)={expr}\n"),
            limits.source_bytes,
        )?;
    }
    append(&mut out, "print(", limits.source_bytes)?;
    sum_calls(&mut out, 0, count, arg, limits.source_bytes)?;
    append(&mut out, ")\n", limits.source_bytes)?;
    Ok(out)
}

impl Frontend for Exp19 {
    fn version(&self) -> &'static str {
        VERSION
    }

    fn compile(&self, source: &[u8], label: &str, limits: Limits) -> Result<VerifiedModule> {
        let expanded = expand(source, limits)?;
        Exp05.compile(expanded.as_bytes(), label, limits)
    }
}
