import io
import json
from unittest.mock import Mock

import pytest

from decision_cli import cli


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DECISION_CLI_PROFILE", raising=False)
    profiles = tmp_path / "my-profiles"
    profiles.mkdir()
    for name in ("first", "second", "third"):
        (profiles / f"{name}.toml").write_text(
            f'[questions.{name}]\ntype="noul"\ninstructions="Is this a request?"\n'
        )
    config = tmp_path / "config.toml"
    config.write_text(
        'profiles_dir="my-profiles"\ndefault_profile="first"\njson=true\n'
        '[providers.local]\nendpoint="http://localhost:4567/v1/systemone"\n'
    )
    monkeypatch.setenv("DECISION_CLI_CONFIG", str(config))
    send = Mock(return_value={"answers": {}})
    monkeypatch.setattr(cli, "send", send)
    return send


def test_profile_selection(client, monkeypatch):
    cli.main(["Hello"])
    req, timeout = client.call_args.args
    assert (req.full_url, timeout) == ("http://localhost:4567/v1/systemone", 30)
    body = json.loads(req.data)
    assert "model" not in body
    assert "profile" not in body
    assert "first" in body["questions"]

    monkeypatch.setenv("DECISION_CLI_PROFILE", "second")
    cli.main(["Hello"])
    assert "second" in json.loads(client.call_args.args[0].data)["questions"]
    cli.main(["-p", "third", "Hello"])
    assert "third" in json.loads(client.call_args.args[0].data)["questions"]


def test_profile_file_and_stdin(client, monkeypatch, tmp_path):
    profile = tmp_path / "temp.toml"
    profile.write_text(
        '[questions.tool]\ntype="choice"\ninstructions="Pick"\n'
        '[questions.tool.criteria]\na="One"\nb="Two"\n'
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("From pipe"))
    cli.main(["-f", str(profile)])
    req, _ = client.call_args.args
    assert req.full_url == "http://localhost:4567/v1/systemone"
    body = json.loads(req.data)
    assert body["state"] == "From pipe"
    assert body["questions"]["tool"]["criteria"] == {"a": "One", "b": "Two"}


@pytest.mark.parametrize(
    "flags,kind,criteria",
    [
        ([], "noul", None),
        (["-c", "a", "b"], "choice", {"a": "a", "b": "b"}),
        (["--score", "a", "b"], "score", ["a", "b"]),
    ],
)
def test_direct_question(client, flags, kind, criteria):
    cli.main(["Some text", "-q", "Question?", *flags])
    result = json.loads(client.call_args.args[0].data)["questions"]["result"]
    assert result["type"] == kind
    assert result.get("criteria") == criteria


def test_profile_converts_only_choice_lists(client, tmp_path):
    profile = tmp_path / "mixed.toml"
    profile.write_text(
        '[questions.intent]\ntype="choice"\ninstructions="Pick"\n'
        'criteria=["request for action", "other"]\n'
        '[questions.urgent]\ntype="score"\ninstructions="Rate"\ncriteria=["low","high"]\n'
        '[questions.reply]\ntype="noul"\ninstructions="Reply?"\n'
    )
    original = profile.read_bytes()
    cli.main(["-f", str(profile), "Hello"])
    questions = json.loads(client.call_args.args[0].data)["questions"]
    assert questions["intent"]["criteria"] == {
        "request for action": "request for action",
        "other": "other",
    }
    assert questions["urgent"]["criteria"] == ["low", "high"]
    assert "criteria" not in questions["reply"]
    assert profile.read_bytes() == original


def test_profile_duplicate_choices_are_not_silently_merged(client, tmp_path):
    profile = tmp_path / "bad.toml"
    profile.write_text('[questions.test]\ntype="choice"\ncriteria=["x","x"]\n')
    with pytest.raises(SystemExit, match="unique"):
        cli.main(["-f", str(profile), "Hello"])
    client.assert_not_called()


def test_list_profiles_is_local(client, capsys):
    cli.main(["--list-profiles"])
    client.assert_not_called()
    assert json.loads(capsys.readouterr().out) == {
        "profiles": ["first", "second", "third"],
        "default": "first",
    }


def test_unknown_profile(client):
    with pytest.raises(SystemExit, match="missing.toml"):
        cli.main(["hello", "-p", "missing"])
    client.assert_not_called()


@pytest.fixture
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("DECISION_CLI_CONFIG", raising=False)
    monkeypatch.delenv("DECISION_CLI_PROFILE", raising=False)
    user_dir = tmp_path / "decision-cli"
    user_dir.mkdir()
    return user_dir


def test_first_run_creates_user_profiles_once(user_dir, capsys):
    profiles = user_dir / "profiles"
    profiles.mkdir()
    custom = profiles / "general.toml"
    custom.write_text("# custom profile")
    cli.main(["--list-profiles", "--json"])
    assert json.loads(capsys.readouterr().out) == {
        "profiles": ["email", "general", "team", "toolfinder"],
        "default": "general",
    }
    assert custom.read_text() == "# custom profile"
    config = user_dir / "config.toml"
    assert config.is_file()
    config.write_text('default_profile="email"\n')
    (profiles / "toolfinder.toml").unlink()
    cli.main(["--list-profiles", "--json"])
    assert json.loads(capsys.readouterr().out) == {
        "profiles": ["email", "general", "team"],
        "default": "email",
    }


def test_first_run_ignores_other_config_files(user_dir, capsys):
    other = user_dir / "cli.toml"
    other.write_text('default_profile="work"\n')
    cli.main(["--list-profiles", "--json"])
    assert json.loads(capsys.readouterr().out)["default"] == "general"
    assert (user_dir / "config.toml").is_file()
    assert other.read_text() == 'default_profile="work"\n'


@pytest.mark.parametrize("field", ["url", "gemini_model", "typesafe_model"])
def test_provider_fields_are_rejected_at_top_level(user_dir, field):
    (user_dir / "config.toml").write_text(f'{field}="value"\n')
    with pytest.raises(SystemExit, match=f"Unknown settings.*{field}"):
        cli.main(["--list-providers"])


def test_explicit_config_overrides_environment(client, tmp_path, capsys):
    alternate = tmp_path / "alternate.toml"
    alternate.write_text('default_profile="work"\n')
    cli.main(["--config", str(alternate), "--list-profiles", "--json"])
    assert json.loads(capsys.readouterr().out)["default"] == "work"


def test_missing_explicit_file_is_an_error(tmp_path):
    config = tmp_path / "missing.toml"
    with pytest.raises(SystemExit, match="missing.toml"):
        cli.main(["--config", str(config), "--list-profiles"])
    assert not config.exists()


def test_skill_prints_standalone_markdown_without_setup(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("DECISION_CLI_CONFIG", str(tmp_path / "missing.toml"))
    monkeypatch.setattr(cli, "settings", Mock(side_effect=AssertionError("read settings")))
    monkeypatch.setattr(cli, "send", Mock(side_effect=AssertionError("sent request")))
    cli.main(["--skill"])
    out, err = capsys.readouterr()
    header, body = out.split("\n---\n", 1)
    assert header.startswith("---\nname: decision-cli\ndescription: ")
    assert "decision-cli --json" in body
    assert "\x1b" not in out
    assert not err
    assert not (tmp_path / "decision-cli").exists()


@pytest.mark.parametrize("args", [["--json"], ["--health"], ["--provider", "local"], ["hello"]])
def test_skill_is_standalone(args, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--skill", *args])
    assert exc.value.code == 2
    assert not capsys.readouterr().out


def test_url_flag_is_rejected(client, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--url", "http://localhost:4444", "--health"])
    assert exc.value.code == 2
    assert "--url" in capsys.readouterr().err
    client.assert_not_called()
