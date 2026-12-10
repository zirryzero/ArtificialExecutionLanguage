#![forbid(unsafe_code)]
//! Bounded JSONL data microtask driver; no access to files or network.
use axl::data;
use std::{
    io::{self, BufRead, Read, Write},
    process::ExitCode,
};

fn run() -> io::Result<u8> {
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
            writeln!(
                output,
                "{}",
                serde_json::json!({"schema":1,"protocol":data::VERSION,"status":"error","code":"D_LIMIT","stage":null})
            )?;
            output.flush()?;
            return Ok(4);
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
