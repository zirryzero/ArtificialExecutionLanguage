use super::{Error, Result};
use axl::{Outcome, Profile, Value, VerifiedModule};
use serde_json::{Value as Json, json};

/// Native JSON strings are AXL strings. {"int":"decimal"} is the portable i64 form.
pub fn arguments(raw: &str, limit: usize) -> Result<Vec<Value>> {
    let error = || {
        Error::new(
            "invoke",
            "H_ARGS_JSON",
            None,
            "Expected a JSON array of typed scalar values",
        )
    };
    if raw.len() > 65536 {
        return Err(Error::new(
            "invoke",
            "F_ARGS_BYTES",
            None,
            "Invocation JSON exceeds 64 KiB",
        ));
    }
    // Valid scalar/tagged arguments contain no unquoted interior commas.
    // Reject wide arrays before materializing serde_json's DOM.
    let mut quoted = false;
    let mut escaped = false;
    let mut commas = 0;
    for b in raw.bytes() {
        if escaped {
            escaped = false;
            continue;
        }
        match b {
            b'\\' if quoted => escaped = true,
            b'"' => quoted = !quoted,
            b',' if !quoted => {
                commas += 1;
                if commas >= limit {
                    return Err(Error::new(
                        "invoke",
                        "F_PARAMETERS",
                        None,
                        "Argument limit exceeded",
                    ));
                }
            }
            _ => {}
        }
    }
    let data: Json = serde_json::from_str(raw).map_err(|_| error())?;
    let args = data.as_array().ok_or_else(error)?;
    if args.len() > limit {
        return Err(Error::new(
            "invoke",
            "F_PARAMETERS",
            None,
            "Argument limit exceeded",
        ));
    }
    args.iter()
        .map(|v| match v {
            Json::Null => Ok(Value::Unit),
            Json::Bool(b) => Ok(Value::Bool(*b)),
            Json::String(s) => Ok(Value::Str(s.as_str().into())),
            Json::Number(n) => n.as_i64().map(Value::Int).ok_or_else(error),
            Json::Object(o) if o.len() == 1 => {
                let s = o.get("int").and_then(Json::as_str).ok_or_else(error)?;
                let n: i64 = s.parse().map_err(|_| error())?;
                if n.to_string() != s {
                    return Err(error());
                }
                Ok(Value::Int(n))
            }
            _ => Err(error()),
        })
        .collect()
}
/// Reuse a verified module across a benchmark vector batch.
pub fn invoke(
    module: &VerifiedModule,
    name: &str,
    raw: &str,
    max_args: usize,
    profile: Profile,
) -> Result<Outcome> {
    if name.len() > 256 {
        return Err(Error::new(
            "invoke",
            "F_ID_BYTES",
            None,
            "Invocation name exceeds 256 bytes",
        ));
    }
    let args = arguments(raw, max_args)?;
    Ok(module.invoke(&name.into(), &args, profile))
}

pub fn observation(out: &Outcome) -> Json {
    let value=out.result.as_ref().ok().map(|v|json!({"type":v.ty().name(),"value":match v{
        Value::Int(n)=>json!(n.to_string()),Value::Str(s)=>json!(s.as_ref()),Value::Bool(b)=>json!(b),Value::Unit=>Json::Null
    }}));
    json!({"schema":1,"status":if out.result.is_ok(){"ok"}else{"error"},"value":value,
        "output":out.output,"fuel_used":out.fuel_used.to_string(),"code":out.result.as_ref().err().map(|d|d.code)})
}
