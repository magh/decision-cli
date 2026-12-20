"""Send typed questions using a provider's request settings."""

import json
import os
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def origin(url: str) -> tuple[str, str | None, int]:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def build_request(name: str, provider: dict, text: str | None, questions: dict) -> Request:
    """Build a decision POST or a health GET for any configured provider."""
    endpoint = provider["endpoint"]
    if text is None:
        if "health" not in provider:
            raise ValueError(f"Provider {name!r} does not support --health")
        req = Request(provider["health"])
        # A separate monitoring service should never receive the decision API key.
        if origin(req.full_url) != origin(endpoint):
            return req
    else:
        body = {provider.get("input_field", "state"): text, "questions": questions}
        if "model" in provider:
            body["model"] = provider["model"]
        req = Request(
            endpoint,
            data=json.dumps(body, allow_nan=False).encode(),
            headers={"Content-Type": "application/json"},
        )

    if "api_key_env" in provider:
        variable = provider["api_key_env"]
        key = os.getenv(variable, "").strip()
        if not key:
            raise ValueError(f"Set {variable} to use --provider {name}")
        header = provider["auth"]
        if header.lower() == "bearer":
            header, key = "Authorization", f"Bearer {key}"
        req.add_unredirected_header(header, key)
    return req


def send(req: Request, timeout: int) -> dict:
    if timeout < 1:
        raise ValueError("Set a positive timeout")
    try:
        with urlopen(req, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise ValueError(f"Server returned HTTP {exc.code}: {detail}") from exc
    except OSError as exc:
        raise ValueError(f"Cannot reach {req.full_url}: {exc}") from exc
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object from the provider")
    return result
