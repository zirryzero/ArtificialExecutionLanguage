#![forbid(unsafe_code)]
//! Bounded JSONL data microtask driver; no access to files or network.
use axl::data;
use std::{
    env,
    io::{self, BufRead, Read, Write},
    process::ExitCode,
};

fn run() -> io::Result<u8> {
    let mut args = env::args_os().skip(1);
    let compact = match args.next() {
        None => false,
        Some(arg) if arg == "--compact" && args.next().is_none() => true,
        _ => {
            eprintln!("usage: axl-data [--compact]");
            return Ok(4);
        }
    };
    let mut session = data::compact::DataSession::new();
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut line = Vec::new();
    loop {
        line.clear();
        let size = (&mut input)
            .take(data::MAX_BYTES as u64 + 1)
            .read_until(b'\n', &mut line)?;
        if size == 0 {
            return Ok(0);
        }
        if size > data::MAX_BYTES {
            if compact {
                writeln!(output, "!D_LIMIT")?;
                output.flush()?;
                return Ok(4);
            }
            writeln!(
                output,
                "{}",
                serde_json::json!({"schema":1,"protocol":data::VERSION,"status":"error","code":"D_LIMIT","stage":null})
            )?;
            output.flush()?;
            return Ok(4);
        }
        if compact {
            let reply = match std::str::from_utf8(&line) {
                Ok(request) => session.reply(request),
                Err(_) => "!D_UTF8".to_owned(),
            };
            writeln!(output, "{reply}")?;
            output.flush()?;
            continue;
        }
        let reply = match std::str::from_utf8(&line) {
            Ok(request) => data::reply(request),
            Err(_) => {
                serde_json::json!({"schema":1,"protocol":data::VERSION,"status":"error","code":"D_UTF8","stage":null})
            }
        };
        writeln!(output, "{reply}")?;
        output.flush()?;
    }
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
