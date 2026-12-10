#![forbid(unsafe_code)]
use axl::{Category, Profile};
use axl_frontend::{Limits, SUPPORTED_SURFACES, surface, wire};
use serde_json::{Value as Json, json};
use std::{
    env,
    fs::File,
    io::{self, Read, Write},
    process::ExitCode,
};

struct Failure {
    exit: u8,
    doc: Json,
}
fn failure(code: &'static str, msg: &'static str) -> Failure {
    Failure {
        exit: 4,
        doc: json!({"schema":1,"phase":"cli","code":code,"message":msg,"severity":"error"}),
    }
}
fn usage() -> Failure {
    failure(
        "C_USAGE",
        "Use axl check|ir|run|invoke [options] file.axl, or axl --version",
    )
}
fn stdout(bytes: &[u8]) -> Result<(), Failure> {
    io::stdout()
        .lock()
        .write_all(bytes)
        .map_err(|_| failure("H_WRITE", "Failed to write stdout"))
}
fn line(s: &str) -> Result<(), Failure> {
    stdout(s.as_bytes())?;
    stdout(b"\n")
}
#[derive(Default)]
struct Options {
    limits: Limits,
    profile: Profile,
    path: Option<String>,
    surface: Option<String>,
    function: Option<String>,
    args: Option<String>,
}
fn number<T: std::str::FromStr>(s: &str) -> Result<T, Failure> {
    s.parse()
        .map_err(|_| failure("C_OPTION", "Invalid integer option"))
}

fn execute(opt: &mut Options) -> Result<(), Failure> {
    let mut args = env::args_os().skip(1).map(|s| {
        s.into_string()
            .map_err(|_| failure("C_UTF8", "Argument must be UTF-8"))
    });
    let cmd = args.next().ok_or_else(usage)??;
    if cmd == "--version" && args.next().is_none() {
        return line(&format!(
            "axl {} {} core@{}",
            env!("CARGO_PKG_VERSION"),
            SUPPORTED_SURFACES.join(" "),
            axl::SEMANTIC_VERSION
        ));
    }
    if !matches!(cmd.as_str(), "check" | "ir" | "run" | "invoke") {
        return Err(usage());
    }
    while let Some(item) = args.next() {
        let key = item?;
        if !key.starts_with("--") {
            if opt.path.replace(key).is_some() {
                return Err(usage());
            }
            continue;
        }
        let val = args.next().ok_or_else(usage)??;
        match key.as_str() {
            "--surface" => opt.surface = Some(val),
            "--function" if cmd == "invoke" => opt.function = Some(val),
            "--args-json" if cmd == "invoke" => opt.args = Some(val),
            "--max-source-bytes" => opt.limits.source_bytes = number(&val)?,
            "--max-tokens" => opt.limits.tokens = number(&val)?,
            "--max-depth" => opt.limits.depth = number(&val)?,
            "--max-functions" => opt.limits.functions = number(&val)?,
            "--max-parameters" => opt.limits.parameters = number(&val)?,
            "--max-nodes" => opt.limits.nodes = number(&val)?,
            "--max-string-bytes" => opt.limits.string_bytes = number(&val)?,
            "--max-diagnostic-bytes" => {
                let n = number(&val)?;
                if n < 128 {
                    return Err(failure(
                        "C_OPTION",
                        "Diagnostic budget must be at least 128",
                    ));
                }
                opt.limits.diagnostic_bytes = n
            }
            "--fuel" => opt.profile.fuel = number(&val)?,
            "--max-frames" => opt.profile.max_frames = number(&val)?,
            "--max-output-bytes" => opt.profile.output_bytes = number(&val)?,
            _ => return Err(usage()),
        }
    }
    let path = opt.path.as_deref().ok_or_else(usage)?;
    let frontend = surface(opt.surface.as_deref().unwrap_or("infija")).map_err(|e| Failure {
        exit: 4,
        doc: e.json(path),
    })?;
    let mut data = Vec::new();
    File::open(path)
        .and_then(|f| {
            f.take((opt.limits.source_bytes as u64).saturating_add(1))
                .read_to_end(&mut data)
        })
        .map_err(|_| failure("H_READ", "Failed to read source file"))?;
    let module = frontend
        .compile(&data, path, opt.limits)
        .map_err(|e| Failure {
            exit: if e.phase == "config" { 4 } else { 2 },
            doc: e.json(path),
        })?;
    match cmd.as_str() {
        "check" => return Ok(()),
        "ir" => return line(&module.canonical_json()),
        _ => {}
    }
    let out = if cmd == "invoke" {
        let id = opt.function.as_deref().ok_or_else(usage)?;
        let raw = opt.args.as_deref().ok_or_else(usage)?;
        let out =
            wire::invoke(&module, id, raw, opt.limits.parameters, opt.profile).map_err(|e| {
                Failure {
                    exit: 4,
                    doc: e.json(path),
                }
            })?;
        line(&wire::observation(&out).to_string())?;
        out
    } else {
        let out = module.run(opt.profile);
        stdout(out.output.as_bytes())?;
        out
    };
    out.result.map(|_| ()).map_err(|d| Failure {
        exit: if d.category == Category::Host { 4 } else { 3 },
        doc: d.to_json(),
    })
}
fn main() -> ExitCode {
    let mut options = Options::default();
    match execute(&mut options) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            let mut bytes = Vec::new();
            let mut writer = BudgetWriter {
                bytes: &mut bytes,
                remaining: options.limits.diagnostic_bytes - 1,
            };
            if serde_json::to_writer(&mut writer, &e.doc).is_err() {
                bytes=json!({"schema":1,"code":e.doc["code"],"phase":e.doc["phase"],"truncated":true}).to_string().into_bytes();
            }
            bytes.push(b'\n');
            let _ = io::stderr().lock().write_all(&bytes);
            ExitCode::from(e.exit)
        }
    }
}

struct BudgetWriter<'a> {
    bytes: &'a mut Vec<u8>,
    remaining: usize,
}
impl Write for BudgetWriter<'_> {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        if data.len() > self.remaining {
            return Err(io::Error::other("diagnostic budget exhausted"));
        }
        self.bytes.extend_from_slice(data);
        self.remaining -= data.len();
        Ok(data.len())
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}
