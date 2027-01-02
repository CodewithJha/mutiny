"""Known adapter packages shared by setup checks and Hosted reporting."""

ADAPTER_PACKAGES = (
    ("mutiny_anthropic", "mutiny-anthropic"),
    ("mutiny_autogen", "mutiny-autogen"),
    ("mutiny_crewai", "mutiny-crewai"),
    ("mutiny_google_adk", "mutiny-google-adk"),
    ("mutiny_http", "mutiny-http"),
    ("mutiny_langgraph", "mutiny-langgraph"),
    ("mutiny_llamaindex", "mutiny-llamaindex"),
    ("mutiny_mcp", "mutiny-mcp"),
    ("mutiny_openai_agents", "mutiny-openai-agents"),
    ("mutiny_pydantic_ai", "mutiny-pydantic-ai"),
    ("mutiny_smolagents", "mutiny-smolagents"),
    ("mutiny_strands", "mutiny-strands"),
)


def adapter_name(adapter: object) -> str:
    """Identify packaged adapters without importing SDKs or reporting custom module names."""
    package = type(adapter).__module__.partition(".")[0]
    if any(package == module for module, _ in ADAPTER_PACKAGES):
        return package.removeprefix("mutiny_")
    return "openai_agents"
