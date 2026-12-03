use super::*;

#[test]
fn direct_api_url_supports_standard_and_profile_overrides() {
    let _lock = jcode_base::storage::lock_test_env();
    let _standard = EnvVarGuard::set("ANTHROPIC_BASE_URL", "https://proxy.example/");
    assert_eq!(direct_api_url(), "https://proxy.example/v1/messages");

    let _profile = EnvVarGuard::set(
        "JCODE_ANTHROPIC_API_BASE",
        "https://gateway.example/anthropic/v1/messages",
    );
    assert_eq!(
        direct_api_url(),
        "https://gateway.example/anthropic/v1/messages"
    );
}

#[test]
fn configured_direct_headers_parse_and_reject_invalid_values() {
    let _lock = jcode_base::storage::lock_test_env();
    let _headers = EnvVarGuard::set(
        "JCODE_ANTHROPIC_HEADERS",
        r#"{"x-tenant":"alpha","x-route":"claude"}"#,
    );
    let parsed = configured_direct_headers().expect("valid custom headers");
    assert_eq!(parsed.get("x-tenant").unwrap(), "alpha");
    assert_eq!(parsed.get("x-route").unwrap(), "claude");

    let _invalid = EnvVarGuard::set("JCODE_ANTHROPIC_HEADERS", r#"{"bad header":"x"}"#);
    assert!(configured_direct_headers().is_err());
}

#[test]
fn anthropic_auth_token_selects_bearer_without_affecting_explicit_profile_auth() {
    let _lock = jcode_base::storage::lock_test_env();
    let _token = EnvVarGuard::set("ANTHROPIC_AUTH_TOKEN", "gateway-token");
    assert_eq!(direct_auth_mode(), "bearer");

    let _explicit = EnvVarGuard::set("JCODE_ANTHROPIC_AUTH", "header");
    assert_eq!(direct_auth_mode(), "header");
}

#[test]
fn named_profile_runtime_captures_transport_and_credential_immutably() {
    let _lock = jcode_base::storage::lock_test_env();
    let _base = EnvVarGuard::set("JCODE_ANTHROPIC_API_BASE", "https://one.example/v1");
    let _auth = EnvVarGuard::set("JCODE_ANTHROPIC_AUTH", "bearer");
    let _key_name = EnvVarGuard::set("JCODE_ANTHROPIC_API_KEY_NAME", "PROFILE_ONE_KEY");
    let _key = EnvVarGuard::set("PROFILE_ONE_KEY", "one-secret");
    let provider = AnthropicProvider::new();

    let _changed_base = EnvVarGuard::set("JCODE_ANTHROPIC_API_BASE", "https://two.example/v1");
    let _changed_key = EnvVarGuard::set("PROFILE_ONE_KEY", "two-secret");
    assert_eq!(
        provider.direct_transport.api_url,
        "https://one.example/v1/messages"
    );
    assert_eq!(provider.direct_transport.auth_mode, "bearer");
    assert_eq!(
        provider.profile_api_key.as_ref().unwrap().as_ref().unwrap(),
        "one-secret"
    );
}

#[test]
fn named_anthropic_profile_accepts_its_configured_custom_model() {
    let _lock = jcode_base::storage::lock_test_env();
    let _home = tempfile::TempDir::new().expect("temp home");
    let _home_guard = EnvVarGuard::set("JCODE_HOME", _home.path());
    std::fs::write(
        _home.path().join("config.toml"),
        r#"
        [providers.custom]
        type = "anthropic-compatible"
        base_url = "http://localhost:12345/v1"
        default_model = "claude-private"
        "#,
    )
    .expect("write config");
    jcode_base::config::Config::invalidate_cache();
    let _profile = EnvVarGuard::set("JCODE_NAMED_PROVIDER_PROFILE", "custom");
    let models = active_anthropic_profile_models().expect("active profile models");
    assert!(models.iter().any(|model| model == "claude-private"));
    assert!(!models.iter().any(|model| model == "not-configured"));
    drop(_profile);
    drop(_home_guard);
    jcode_base::config::Config::invalidate_cache();
}

#[test]
fn oauth_url_default() {
    let _lock = jcode_base::storage::lock_test_env();
    let _unset = EnvVarGuard::set("ANTHROPIC_BASE_URL", "");
    assert_eq!(
        oauth_api_url().unwrap(),
        "https://api.anthropic.com/v1/messages?beta=true"
    );
}

#[test]
fn oauth_url_custom_loopback() {
    let _lock = jcode_base::storage::lock_test_env();
    let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", "http://127.0.0.1:8787/tok/");
    assert_eq!(
        oauth_api_url().unwrap(),
        "http://127.0.0.1:8787/tok/v1/messages?beta=true"
    );
}

#[test]
fn oauth_url_rejects_remote_http() {
    let _lock = jcode_base::storage::lock_test_env();
    let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", "http://example.com");
    assert!(oauth_api_url().is_err());
    let _https = EnvVarGuard::set("ANTHROPIC_BASE_URL", "https://example.com");
    assert_eq!(
        oauth_api_url().unwrap(),
        "https://example.com/v1/messages?beta=true"
    );
    let _localhost = EnvVarGuard::set("ANTHROPIC_BASE_URL", "http://localhost:9/x");
    assert!(oauth_api_url().is_ok());
    let _v6 = EnvVarGuard::set("ANTHROPIC_BASE_URL", "http://[::1]:9/x");
    assert!(oauth_api_url().is_ok());
}

#[test]
fn oauth_custom_base_disables_first_party_server_tools() {
    let _lock = jcode_base::storage::lock_test_env();
    let provider = AnthropicProvider::new();
    let _unset = EnvVarGuard::set("ANTHROPIC_BASE_URL", "");
    assert!(provider.server_tools_supported(true));
    let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", "http://127.0.0.1:8787/tok");
    assert!(!provider.server_tools_supported(true));
}

fn capture_oauth_request_head() -> String {
    use std::io::{Read, Write};
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let _base = EnvVarGuard::set(
        "ANTHROPIC_BASE_URL",
        format!("http://{}/tok", listener.local_addr().unwrap()),
    );
    let home = tempfile::tempdir().unwrap();
    let _home = EnvVarGuard::set("JCODE_HOME", home.path());
    let server = std::thread::spawn(move || {
        let (mut socket, _) = listener.accept().unwrap();
        socket
            .set_read_timeout(Some(std::time::Duration::from_secs(5)))
            .unwrap();
        let mut request = Vec::new();
        let mut head = String::new();
        loop {
            let mut chunk = [0; 4096];
            let read = socket.read(&mut chunk).unwrap();
            assert!(read > 0);
            request.extend_from_slice(&chunk[..read]);
            if let Some(end) = request.windows(4).position(|w| w == b"\r\n\r\n") {
                head = String::from_utf8_lossy(&request[..end]).to_string();
                let length: usize = head
                    .lines()
                    .find_map(|line| {
                        let (key, value) = line.split_once(':')?;
                        key.eq_ignore_ascii_case("content-length")
                            .then(|| value.trim().parse().unwrap())
                    })
                    .unwrap();
                if request.len() >= end + 4 + length {
                    break;
                }
            }
        }
        let body = "event: message_stop\ndata: {}\n\n";
        write!(socket, "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()).unwrap();
        head
    });
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    runtime.block_on(async {
        let (tx, _rx) = mpsc::channel(100);
        let mut transport = DirectTransportConfig::from_env();
        transport.auth_mode = "none".into();
        let request = ApiRequest {
            model: "claude-sonnet-4-6".into(),
            max_tokens: 16,
            system: None,
            messages: vec![],
            tools: None,
            metadata: None,
            thinking: None,
            output_config: None,
            temperature: None,
            service_tier: None,
            stream: true,
        };
        let _ = stream_response(
            Client::builder().no_proxy().build().unwrap(),
            "oauth-token".into(),
            true,
            &request,
            tx,
            "claude-sonnet-4-6",
            "session-abc",
            &transport,
            jcode_provider_core::request_compression::CompressionMode::Off,
            &mut false,
            None,
        )
        .await;
    });
    server.join().unwrap()
}

#[test]
fn oauth_request_reaches_custom_base_url() {
    let _lock = jcode_base::storage::lock_test_env();
    let head = capture_oauth_request_head();
    assert!(
        head.starts_with("POST /tok/v1/messages?beta=true "),
        "{head}"
    );
    assert!(
        head.to_ascii_lowercase()
            .contains("authorization: bearer oauth-token"),
        "{head}"
    );
}

#[test]
fn oauth_request_carries_claude_code_session_id_header() {
    let _lock = jcode_base::storage::lock_test_env();
    let head = capture_oauth_request_head();
    assert!(
        head.to_ascii_lowercase()
            .contains("x-claude-code-session-id: session-abc"),
        "{head}"
    );
}

#[test]
fn direct_api_url_accepts_base_with_or_without_v1() {
    let _lock = jcode_base::storage::lock_test_env();
    for base in ["https://gw/v1", "https://gw/v1/"] {
        let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", base);
        assert_eq!(direct_api_url(), "https://gw/v1/messages", "{base}");
    }
    let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", "https://gw");
    assert_eq!(direct_api_url(), "https://gw/v1/messages");
}

#[test]
fn oauth_api_url_accepts_base_with_or_without_v1() {
    let _lock = jcode_base::storage::lock_test_env();
    for base in ["https://gw/v1", "https://gw/v1/"] {
        let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", base);
        assert_eq!(
            oauth_api_url().unwrap(),
            "https://gw/v1/messages?beta=true",
            "{base}"
        );
    }
    let _base = EnvVarGuard::set("ANTHROPIC_BASE_URL", "https://gw");
    assert_eq!(oauth_api_url().unwrap(), "https://gw/v1/messages?beta=true");
}

#[test]
fn session_id_header_only_for_oauth_on_custom_base() {
    let _lock = jcode_base::storage::lock_test_env();
    let _custom = EnvVarGuard::set("ANTHROPIC_BASE_URL", "https://gw");
    assert!(sends_session_id_header(true));
    assert!(!sends_session_id_header(false));
    let _default = EnvVarGuard::set("ANTHROPIC_BASE_URL", "");
    assert!(!sends_session_id_header(true));
    assert!(!sends_session_id_header(false));
}
