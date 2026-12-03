use jcode_provider_core::ActiveProvider;

fn feature_name(provider: ActiveProvider) -> Option<(&'static str, bool)> {
    match provider {
        ActiveProvider::Claude => None,
        ActiveProvider::OpenAI => Some(("openai", cfg!(feature = "provider-openai"))),
        ActiveProvider::Copilot => Some(("copilot", cfg!(feature = "provider-copilot"))),
        ActiveProvider::Antigravity => {
            Some(("antigravity", cfg!(feature = "provider-antigravity")))
        }
        ActiveProvider::Gemini => Some(("gemini", cfg!(feature = "provider-gemini"))),
        ActiveProvider::Cursor => Some(("cursor", cfg!(feature = "provider-cursor"))),
        ActiveProvider::Bedrock => Some(("bedrock", cfg!(feature = "provider-bedrock"))),
        ActiveProvider::OpenRouter => Some(("openrouter", cfg!(feature = "provider-openrouter"))),
    }
}

pub(crate) fn is_provider_built(provider: ActiveProvider) -> bool {
    feature_name(provider).is_none_or(|(_, built)| built)
}

pub(crate) fn ensure_provider_built(provider: ActiveProvider) -> anyhow::Result<()> {
    match feature_name(provider) {
        Some((name, false)) => anyhow::bail!(
            "provider {name} is not built into this jcode; rebuild with --features provider-{name}"
        ),
        _ => Ok(()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unbuilt_provider_reports_rebuild_hint() {
        let error = ensure_provider_built(ActiveProvider::Gemini).expect_err("gemini not built");
        assert_eq!(
            error.to_string(),
            "provider gemini is not built into this jcode; rebuild with --features provider-gemini"
        );
    }

    #[test]
    fn claude_is_always_built() {
        assert!(ensure_provider_built(ActiveProvider::Claude).is_ok());
    }
}
