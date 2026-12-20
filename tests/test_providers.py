import io
import json
from http.client import HTTPMessage
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from decision_cli import cli, providers


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for name in (
        "DECISION_CLI_CONFIG",
        "DECISION_CLI_PROFILE",
        "GEMINI_API_KEY",
        "TYPESAFE_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    request = Mock(return_value=io.BytesIO(b'{"answers": {}}'))
    monkeypatch.setattr(providers, "urlopen", request)
    return request


def test_local_default_is_independent_of_api_keys(http, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    cli.main(["-p", "team", "My subscription was billed twice"])
    req = http.call_args.args[0]
    assert req.full_url == "http://127.0.0.1:8484/v1/systemone"
    assert req.get_method() == "POST"
    assert req.header_items() == [("Content-type", "application/json")]
    body = json.loads(req.data)
    assert set(body) == {"state", "questions"}
    assert "billing" in body["questions"]["team"]["criteria"]


def test_local_health(http, capsys):
    http.return_value = io.BytesIO(b'{"status":"ok"}')
    cli.main(["--health", "--timeout", "2"])
    req = http.call_args.args[0]
    assert req.full_url == "http://127.0.0.1:8484/health"
    assert req.get_method() == "GET"
    assert http.call_args.kwargs["timeout"] == 2
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}


def test_gemini_with_email_profile(http, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    monkeypatch.setenv("TYPESAFE_API_KEY", "other-key")
    reply = {
        "answers": {
            "category": {"type": "choice", "choice": "invoice", "probabilities": {"invoice": 0.95}},
            "urgency": {
                "type": "score",
                "score": 1.75,
                "legend": {"0": "low", "1": "med", "2": "high", "3": "critical"},
            },
            "reply": {"type": "noul", "noul": 0.89},
        },
        "usage": {"total_output_tokens": 0, "total_input_tokens": 42},
    }
    http.return_value = io.BytesIO(json.dumps(reply).encode())
    cli.main(["--provider", "gemini", "-p", "email", "Invoice #42. Please reply."])
    req = http.call_args.args[0]
    assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/decisions"
    assert req.get_method() == "POST"
    assert req.get_header("X-goog-api-key") == "fixture"
    assert not req.has_header("Authorization")
    assert "X-goog-api-key" not in req.headers  # do not forward on redirects
    assert b"fixture" not in req.data
    body = json.loads(req.data)
    assert set(body) == {"model", "input", "questions"}
    assert body["model"] == "gemini-decision-2"
    assert body["input"] == "Invoice #42. Please reply."
    qs = body["questions"]
    assert qs["category"]["criteria"]["invoice"] == "invoice"
    assert qs["urgency"]["criteria"] == ["low", "normal", "high", "critical"]
    assert qs["reply"]["type"] == "noul"
    assert capsys.readouterr().out.splitlines() == [
        "category: invoice (95.0%)",
        "urgency: 1.75 / 3",
        "reply: yes probability 89.0%",
    ]


def test_typesafe_uses_same_email_profile_as_local(http, monkeypatch, capsys):
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    monkeypatch.setenv("GEMINI_API_KEY", "other-key")
    args = ["-p", "email", "Invoice #42. Please reply."]
    cli.main(args)
    local_body = json.loads(http.call_args.args[0].data)

    http.return_value = io.BytesIO(b'{"answers":{"reply":{"type":"noul","noul":0.89}}}')
    cli.main(["--provider", "typesafe", *args])
    req = http.call_args.args[0]
    assert req.full_url == "https://api.typesafe.ai/v1/systemone"
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer fixture"
    assert "Authorization" not in req.headers  # do not forward on redirects
    assert not req.has_header("X-goog-api-key")
    assert json.loads(req.data) == {**local_body, "model": "jev-1.16.0"}
    assert capsys.readouterr().out == "reply: yes probability 89.0%\n"


def test_json_preserves_provider_response(http, capsys):
    raw = b'{"answers":{"result":{"type":"noul","noul":0.8}},"usage":{"total_tokens":88}}'
    http.return_value = io.BytesIO(raw)
    cli.main(["--json", "Need help", "-q", "Request?"])
    assert json.loads(capsys.readouterr().out) == json.loads(raw)


@pytest.fixture
def custom(http, tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(
        'provider = "office"\n'
        "[providers.office]\n"
        'endpoint = "http://localhost:8123/decide"\n'
        'health = "http://localhost:8123/ready"\n'
        "[providers.cloud]\n"
        'endpoint = "https://decision.example/predict"\n'
        'model = "custom-1"\n'
        'input_field = "document"\n'
        'api_key_env = "OFFICE_DECISION_KEY"\n'
        'auth = "X-Decision-Key"\n'
    )
    monkeypatch.setenv("DECISION_CLI_CONFIG", str(config))
    monkeypatch.delenv("OFFICE_DECISION_KEY", raising=False)
    return config


def test_configured_default_and_named_override(custom, http, monkeypatch):
    args = ["Please reply", "-q", "Reply needed?"]
    questions = {"result": {"type": "noul", "instructions": "Reply needed?"}}
    cli.main(args)
    req = http.call_args.args[0]
    assert req.full_url == "http://localhost:8123/decide"
    assert json.loads(req.data) == {"state": "Please reply", "questions": questions}
    assert req.header_items() == [("Content-type", "application/json")]

    monkeypatch.setenv("OFFICE_DECISION_KEY", "fixture")
    http.return_value = io.BytesIO(b'{"answers":{}}')
    cli.main(["--provider", "cloud", *args])
    req = http.call_args.args[0]
    assert req.full_url == "https://decision.example/predict"
    assert json.loads(req.data) == {
        "document": "Please reply",
        "questions": questions,
        "model": "custom-1",
    }
    assert req.get_header("X-decision-key") == "fixture"
    assert "X-decision-key" not in req.headers


def test_custom_health(custom, http, capsys):
    http.return_value = io.BytesIO(b'{"ready":true}')
    cli.main(["--health"])
    req = http.call_args.args[0]
    assert req.get_method() == "GET"
    assert req.full_url == "http://localhost:8123/ready"
    assert json.loads(capsys.readouterr().out) == {"ready": True}


@pytest.mark.parametrize(
    "health,expected",
    [
        ("https://example.org:443/ready", "Bearer fixture"),
        ("https://status.example.org/ready", None),
        ("https://example.org:8080/ready", None),
        ("http://example.org/ready", None),
    ],
)
def test_health_key_only_goes_to_decision_origin(custom, http, monkeypatch, health, expected):
    custom.write_text(
        '[providers.office]\nendpoint="https://example.org/decide"\n'
        f'health="{health}"\nauth="bearer"\napi_key_env="OFFICE_DECISION_KEY"\n'
    )
    monkeypatch.setenv("OFFICE_DECISION_KEY", "fixture")
    cli.main(["--provider", "office", "--health"])
    req = http.call_args.args[0]
    assert req.full_url == health
    assert req.get_header("Authorization") == expected


def test_list_providers_offline(custom, http, capsys):
    cli.main(["--list-providers", "--json"])
    assert json.loads(capsys.readouterr().out) == {
        "providers": ["cloud", "gemini", "local", "office", "typesafe"],
        "default": "office",
    }
    cli.main(["--list-providers"])
    assert "office (default)" in capsys.readouterr().out.splitlines()
    http.assert_not_called()


@pytest.mark.parametrize(
    "args,error",
    [
        (["--provider", "missing", "hello"], "Unknown provider.*office"),
        (["--provider", "cloud", "--health"], "health"),
        (["--provider", "cloud", "hello", "-q", "Hi?"], "OFFICE_DECISION_KEY"),
    ],
)
def test_provider_errors_stay_offline(custom, http, args, error):
    with pytest.raises(SystemExit, match=error):
        cli.main(args)
    http.assert_not_called()


def test_replacing_preset_does_not_inherit_auth_or_fields(custom, http, monkeypatch):
    custom.write_text('[providers.gemini]\nendpoint="https://other.example/decide"\n')
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    cli.main(["--provider", "gemini", "Hello", "-q", "Greeting?"])
    req = http.call_args.args[0]
    assert req.full_url == "https://other.example/decide"
    assert req.header_items() == [("Content-type", "application/json")]
    assert set(json.loads(req.data)) == {"state", "questions"}


def test_local_preset_can_be_replaced_with_authenticated_provider(custom, http, monkeypatch):
    custom.write_text(
        '[providers.local]\nendpoint="https://example.org/decide"\n'
        'auth="bearer"\napi_key_env="OFFICE_DECISION_KEY"\n'
    )
    monkeypatch.setenv("OFFICE_DECISION_KEY", "fixture")
    cli.main(["Hello", "-q", "Greeting?"])
    req = http.call_args.args[0]
    assert req.full_url == "https://example.org/decide"
    assert req.get_header("Authorization") == "Bearer fixture"
    http.assert_called_once()


@pytest.mark.parametrize(
    "definition,error",
    [
        ('model="only"', "endpoint"),
        ('endpoint="file:///tmp/test"', "HTTP"),
        ('endpoint="https://example.org"\nextra=1', "extra"),
        ('endpoint="https://example.org"\nmodel=3', "model"),
        ('endpoint="https://example.org"\ninput_field="questions"', "input_field"),
        ('endpoint="https://example.org"\nhealth="file:///tmp/test"', "health"),
        ('endpoint="https://example.org"\nauth="bearer"', "api_key_env"),
        ('endpoint="https://example.org"\napi_key_env="TOKEN"', "auth"),
        ('endpoint="https://example.org"\nauth="bad header"\napi_key_env="TOKEN"', "auth"),
        ('endpoint="https://example.org"\nauth="bearer"\napi_key_env="bad name"', "api_key_env"),
    ],
)
def test_invalid_provider_config(custom, http, definition, error):
    custom.write_text(f"[providers.custom]\n{definition}\n")
    with pytest.raises(SystemExit, match=error):
        cli.main(["--provider", "custom", "hello", "-q", "Hi?"])
    http.assert_not_called()


@pytest.mark.parametrize("provider", ["gemini", "typesafe"])
@pytest.mark.parametrize(
    "args,error",
    [
        (["hello"], "API_KEY"),
        (["--health"], "health"),
    ],
)
def test_hosted_invalid_requests_stay_offline(http, provider, args, error):
    with pytest.raises(SystemExit, match=error):
        cli.main(["--provider", provider, *args])
    http.assert_not_called()


@pytest.mark.parametrize("provider", ["gemini", "typesafe"])
def test_hosted_list_profiles_needs_no_key(http, capsys, provider):
    cli.main(["--provider", provider, "--list-profiles"])
    assert "team" in capsys.readouterr().out
    http.assert_not_called()


def test_request_failure_has_no_fallback(http):
    http.side_effect = HTTPError(
        "http://localhost", 503, "Unavailable", HTTPMessage(), io.BytesIO(b"busy")
    )
    with pytest.raises(SystemExit, match="HTTP 503.*busy"):
        cli.main(["text"])
    http.assert_called_once()
