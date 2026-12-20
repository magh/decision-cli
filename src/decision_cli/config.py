"""Read user settings and seed editable defaults on first use."""

import os
import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

TEMPLATES = Path(__file__).with_name("defaults")
CONFIG_TEMPLATE = TEMPLATES / "config.toml"
PROVIDER_FIELDS = {"endpoint", "health", "input_field", "model", "api_key_env", "auth"}


def read_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc


def initialize(file: Path) -> None:
    """Seed the starter profiles and config once, preserving existing files."""
    for source in [*(TEMPLATES / "profiles").glob("*.toml"), CONFIG_TEMPLATE]:
        target = file.parent / source.relative_to(TEMPLATES)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as output:
                output.write(source.read_bytes())
        except FileExistsError:
            pass


def validate_url(value: str, setting: str) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.fragment
        or any(char.isspace() for char in value)
    ):
        raise ValueError(f"Expected an HTTP(S) URL without credentials or a fragment for {setting}")
    if parsed.port == 0:
        raise ValueError(f"Invalid port for {setting}")


def validate_provider(name: str, provider: dict) -> None:
    section = f"providers.{name}"
    if not name.strip() or not isinstance(provider, dict):
        raise ValueError(f"Expected a named table for {section}")
    if unknown := provider.keys() - PROVIDER_FIELDS:
        raise ValueError(f"Unknown settings in {section}: {', '.join(sorted(unknown))}")
    for key, value in provider.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Expected a nonempty string for {section}.{key}")
    if "endpoint" not in provider:
        raise ValueError(f"Missing {section}.endpoint")
    for key in ("endpoint", "health"):
        if key in provider:
            validate_url(provider[key], f"{section}.{key}")
    if provider.get("input_field") in {"questions", "model"}:
        raise ValueError(f"{section}.input_field cannot be questions or model")
    if ("api_key_env" in provider) != ("auth" in provider):
        raise ValueError(f"Set both api_key_env and auth in {section}")
    if "auth" in provider and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", provider["auth"]):
        raise ValueError(f"Expected bearer or a header name for {section}.auth")
    if "api_key_env" in provider and not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*", provider["api_key_env"]
    ):
        raise ValueError(f"Expected an environment variable name for {section}.api_key_env")


def settings(path: str | None) -> tuple[Path, dict]:
    override = path or os.getenv("DECISION_CLI_CONFIG")
    if override:
        file = Path(override).expanduser()
    else:
        home = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        file = home / "decision-cli" / CONFIG_TEMPLATE.name
        if not file.exists() and not file.is_symlink():
            initialize(file)

    defaults = read_toml(CONFIG_TEMPLATE)
    data = read_toml(file)
    if unknown := data.keys() - defaults.keys():
        raise ValueError(f"Unknown settings in {file}: {', '.join(sorted(unknown))}")
    for key, value in data.items():
        if type(value) is not type(defaults[key]):
            raise ValueError(f"Expected {key} to be {type(defaults[key]).__name__} in {file}")

    # Replace whole tables so a new endpoint cannot inherit a preset's API key.
    data["providers"] = defaults["providers"] | data.get("providers", {})
    for name, provider in data["providers"].items():
        validate_provider(name, provider)
    return file.absolute().parent, defaults | data
