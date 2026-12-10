#![forbid(unsafe_code)]
//! Bounded data driver; only trusted startup arguments grant file snapshots.
use axl::data;
use std::{
    env,
    fs::File,
    io::{self, BufRead, Read, Write},
    process::ExitCode,
};

fn run() -> io::Result<u8> {
    let mut args = env::args_os().skip(1);
    let mut session = data::compact::DataSession::new();
    let compact = match args.next() {
        None => false,
        Some(arg) if arg == "--compact" => true,
        _ => {
            eprintln!("usage: axl-data [--compact [--read-json PATH | --read-csv PATH]...]");
            return Ok(4);
        }
    };
    while let Some(kind) = args.next() {
        if kind != "--read-json" && kind != "--read-csv" {
            eprintln!("D_HOST_ARGS");
            return Ok(4);
        }
        let Some(path) = args.next() else {
            eprintln!("D_HOST_ARGS");
            return Ok(4);
        };
        // Paths are chosen by the trusted launcher, never by stdin requests.
        // This is not an adversarial filesystem sandbox.
        if !std::fs::metadata(&path)?.is_file() {
            eprintln!("D_HOST_FILE");
            return Ok(4);
        }
        let file = File::open(path)?;
        if !file.metadata()?.is_file() {
            eprintln!("D_HOST_FILE");
            return Ok(4);
        }
        let mut bytes = Vec::new();
        file.take(data::MAX_BYTES as u64 + 1)
            .read_to_end(&mut bytes)?;
        if bytes.len() > data::MAX_BYTES {
            eprintln!("D_LIMIT");
            return Ok(4);
        }
        let Ok(source) = std::str::from_utf8(&bytes) else {
            eprintln!("D_UTF8");
            return Ok(4);
        };
        let result = if kind == "--read-json" {
            session.retain_json(source)
        } else {
            session.retain_csv(source)
        };
        if let Err(e) = result {
            eprintln!("{}", e.code);
            return Ok(4);
        }
    }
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
