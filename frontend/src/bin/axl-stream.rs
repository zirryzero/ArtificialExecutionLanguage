#![forbid(unsafe_code)]
//! One explicitly granted regular CSV file, bounded read-only queries.
use axl::data::{self, stream};
use std::{
    env,
    fs::File,
    io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write},
    process::ExitCode,
};

fn run() -> io::Result<u8> {
    let mut args = env::args_os().skip(1);
    let Some(path) = args.next() else {
        eprintln!("usage: axl-stream CSV_PATH");
        return Ok(4);
    };
    if args.next().is_some() || !std::fs::metadata(&path)?.is_file() {
        return Ok(4);
    }
    let mut file = File::open(path)?;
    if !file.metadata()?.is_file() {
        return Ok(4);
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
            writeln!(output, "!D_LIMIT")?;
            output.flush()?;
            return Ok(4);
        }
        let reply = match std::str::from_utf8(&line) {
            Ok(query) => {
                file.seek(SeekFrom::Start(0))?;
                match stream::aggregate(BufReader::new(&mut file), query) {
                    Ok(value) => format!("={value}"),
                    Err(e) => format!("!{}", e.code),
                }
            }
            Err(_) => "!D_UTF8".to_owned(),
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
