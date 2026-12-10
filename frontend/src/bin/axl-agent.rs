#![forbid(unsafe_code)]
//! One compact source document, one bounded in-memory session, JSONL replies.
use axl::{Profile, edit::EditSession};
use axl_frontend::{Limits, agent, packed};
use serde_json::json;
use std::{
    env,
    fs::File,
    io::{self, BufRead, Read, Write},
    process::ExitCode,
};

fn run() -> io::Result<u8> {
    let mut args = env::args_os().skip(1);
    let Some(path) = args.next() else {
        eprintln!("usage: axl-agent <packed-source.axl>");
        return Ok(4);
    };
    if args.next().is_some() {
        eprintln!("usage: axl-agent <packed-source.axl>");
        return Ok(4);
    }
    let limits = Limits::default();
    let mut source = Vec::new();
    File::open(path)?
        .take(limits.source_bytes as u64 + 1)
        .read_to_end(&mut source)?;
    let module = match packed::compile(&source, limits) {
        Ok(module) => module,
        Err(e) => {
            eprintln!("{}", e.json("<packed-expanded>"));
            return Ok(2);
        }
    };
    let mut session = EditSession::new(module);
    let mut data_session = axl::data::compact::DataSession::new();
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut line = Vec::new();
    loop {
        line.clear();
        let size = (&mut input)
            .take(agent::MAX_COMMAND_BYTES as u64 + 1)
            .read_until(b'\n', &mut line)?;
        if size == 0 {
            break;
        }
        if size > agent::MAX_COMMAND_BYTES {
            writeln!(
                output,
                "{}",
                json!({"status":"error","code":"A_COMMAND_BYTES"})
            )?;
            output.flush()?;
            return Ok(4);
        }
        let request = match std::str::from_utf8(&line) {
            Ok(s) => s.trim_end_matches(['\r', '\n']),
            Err(_) => {
                writeln!(output, "{}", json!({"status":"error","code":"L_UTF8"}))?;
                output.flush()?;
                continue;
            }
        };
        if request == "q" {
            break;
        }
        // Explicit per-command opt-in; existing JSONL commands are unchanged.
        if let Some(compact) = request.strip_prefix("d17 ") {
            writeln!(output, "{}", data_session.reply(compact))?;
            output.flush()?;
            continue;
        }
        let reply = agent::command(&mut session, request, Profile::default());
        writeln!(output, "{reply}")?;
        output.flush()?;
    }
    Ok(0)
}

fn main() -> ExitCode {
    match run() {
        Ok(code) => ExitCode::from(code),
        Err(e) => {
            eprintln!("{e}");
            ExitCode::from(4)
        }
    }
}
