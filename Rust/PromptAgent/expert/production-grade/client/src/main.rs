// Calls a deployed prompt agent through the AI Gateway and prints its reply.
// The bearer token comes from your `az login`; it is never read from a file or printed.
use std::env;
use std::process::{exit, Command};

fn var(name: &str) -> String {
    env::var(name).unwrap_or_else(|_| {
        eprintln!("set the environment variable {name}");
        exit(2)
    })
}

fn main() {
    let question = env::args().skip(1).collect::<Vec<_>>().join(" ");
    let gateway = var("GATEWAY_URL");
    let project = var("PROJECT");
    let app_id = var("AGENTS_APP_ID");
    let agent = env::var("AGENT_NAME").unwrap_or_else(|_| "production-prompt-agent".into());
    if question.is_empty() {
        eprintln!("usage: cargo run --release -- \"your question\"");
        exit(2);
    }

    // `az` is a .cmd file on Windows, which std::process::Command cannot find by name.
    let mut az = if cfg!(windows) {
        let mut c = Command::new("cmd");
        c.args(["/C", "az"]);
        c
    } else {
        Command::new("az")
    };
    let out = az
        .args(["account", "get-access-token", "--scope", &format!("{app_id}/.default")])
        .args(["--query", "accessToken", "-o", "tsv"])
        .output()
        .unwrap_or_else(|e| {
            eprintln!("cannot run az: {e}");
            exit(1)
        });
    let token = String::from_utf8_lossy(&out.stdout).trim().to_string();
    if !out.status.success() || token.is_empty() {
        eprintln!("az could not get a token (run az login): {}", String::from_utf8_lossy(&out.stderr).trim());
        exit(1);
    }

    let url = format!("{}/ai/{project}/{agent}/openai/v1/responses", gateway.trim_end_matches('/'));
    let resp = reqwest::blocking::Client::new()
        .post(&url)
        .bearer_auth(&token)
        .json(&serde_json::json!({ "input": question }))
        .send()
        .unwrap_or_else(|e| {
            eprintln!("request to {url} failed: {e}");
            exit(1)
        });
    if let Some(id) = resp.headers().get("x-correlation-id") {
        eprintln!("x-correlation-id: {}", id.to_str().unwrap_or("(not text)"));
    }
    let status = resp.status();
    let body = resp.text().unwrap_or_default();
    if !status.is_success() {
        eprintln!("HTTP {status}: {body}");
        exit(1);
    }

    // The reply text is every output_text part under output[].content[].
    let mut texts = Vec::new();
    if let Ok(v) = serde_json::from_str::<serde_json::Value>(&body) {
        for item in v["output"].as_array().into_iter().flatten() {
            for part in item["content"].as_array().into_iter().flatten() {
                if part["type"] == "output_text" {
                    if let Some(t) = part["text"].as_str() {
                        texts.push(t.to_string());
                    }
                }
            }
        }
    }
    if texts.is_empty() {
        println!("{body}");
        exit(1);
    }
    println!("{}", texts.join("\n"));
}
