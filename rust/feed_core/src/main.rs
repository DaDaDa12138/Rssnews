use feed_core::{Limits, error_json, parse_to_json_with_base};
use std::io::{self, Read, Write};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

fn arg_value(args: &[String], name: &str) -> Option<String> {
    args.iter()
        .position(|a| a == name)
        .and_then(|i| args.get(i + 1))
        .cloned()
}

fn parse_usize(args: &[String], name: &str, default: usize) -> usize {
    arg_value(args, name)
        .and_then(|v| v.parse::<usize>().ok())
        .unwrap_or(default)
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let limits = Limits {
        max_input_bytes: parse_usize(
            &args,
            "--max-input-bytes",
            Limits::default().max_input_bytes,
        ),
        max_output_bytes: parse_usize(
            &args,
            "--max-output-bytes",
            Limits::default().max_output_bytes,
        ),
        max_entries: parse_usize(&args, "--max-entries", Limits::default().max_entries),
        max_depth: parse_usize(&args, "--max-depth", Limits::default().max_depth),
        timeout_ms: parse_usize(&args, "--timeout-ms", Limits::default().timeout_ms as usize)
            as u64,
    };
    let base_url = arg_value(&args, "--base-url");
    let max_input = limits.max_input_bytes;
    let max_output = limits.max_output_bytes;

    let mut raw = Vec::new();
    let read = io::stdin()
        .by_ref()
        .take(max_input as u64 + 1)
        .read_to_end(&mut raw);
    if let Err(e) = read {
        let _ = writeln!(
            io::stdout(),
            "{}",
            error_json(&feed_core::ParseError {
                code: "stdin_error",
                message: e.to_string()
            })
        );
        std::process::exit(1);
    }
    if raw.len() > max_input {
        let _ = writeln!(
            io::stdout(),
            "{}",
            error_json(&feed_core::ParseError {
                code: "input_too_large",
                message: "feed body exceeds the input limit".to_string()
            })
        );
        std::process::exit(4);
    }

    let (tx, rx) = mpsc::channel();
    let timeout = Duration::from_millis(limits.timeout_ms.max(1));
    thread::spawn(move || {
        let _ = tx.send(parse_to_json_with_base(&raw, &limits, base_url.as_deref()));
    });
    let result = match rx.recv_timeout(timeout) {
        Ok(result) => result,
        Err(_) => {
            let _ = writeln!(
                io::stdout(),
                "{}",
                error_json(&feed_core::ParseError {
                    code: "timeout",
                    message: "feed parsing exceeded the time limit".to_string()
                })
            );
            std::process::exit(2);
        }
    };
    match result {
        Ok(json) => {
            if json.len() > max_output {
                let _ = writeln!(
                    io::stdout(),
                    "{}",
                    error_json(&feed_core::ParseError {
                        code: "output_too_large",
                        message: "serialized feed exceeds the output limit".to_string()
                    })
                );
                std::process::exit(4);
            }
            if let Err(e) = writeln!(io::stdout(), "{json}")
                && e.kind() != io::ErrorKind::BrokenPipe
            {
                std::process::exit(1);
            }
        }
        Err(error) => {
            let code = match error.code {
                "unsupported_json" => 3,
                "input_too_large"
                | "decompressed_too_large"
                | "depth_exceeded"
                | "output_too_large" => 4,
                _ => 1,
            };
            let _ = writeln!(io::stdout(), "{}", error_json(&error));
            std::process::exit(code);
        }
    }
}
