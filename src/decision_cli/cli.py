"""Ask a decision model typed questions about text."""

import argparse
import json
import os
import sys
from importlib.resources import files
from pathlib import Path

from .config import read_toml, settings
from .providers import build_request, send


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text", nargs="?", help="omit or use - to read stdin")
    parser.add_argument("--config", help="override config.toml (or set DECISION_CLI_CONFIG)")
    parser.add_argument(
        "--provider", metavar="NAME", help="select a provider from --list-providers"
    )
    parser.add_argument("--timeout", type=int, help="timeout in seconds")
    parser.add_argument("--json", action=argparse.BooleanOptionalAction, help="show full response")
    parser.add_argument("--skill", action="store_true", help="print the agent SKILL.md and exit")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("-p", "--profile", help="named local profile")
    source.add_argument("-f", "--profile-file", type=Path, help="path to a TOML profile")
    source.add_argument("-q", "--question", help="ask a yes/no question or supply labels below")
    source.add_argument("--list-profiles", action="store_true", help="list available profiles")
    source.add_argument("--list-providers", action="store_true", help="list configured providers")
    source.add_argument("--health", action="store_true", help="check the provider's health URL")
    labels = parser.add_mutually_exclusive_group()
    labels.add_argument("-c", "--choices", nargs="+", help="possible answers for -q")
    labels.add_argument("--score", nargs="+", help="ordered levels for -q, starting at zero")
    argv = sys.argv[1:] if argv is None else argv
    args = parser.parse_args(argv)
    if args.skill and len(argv) != 1:
        parser.error("use --skill by itself")
    if (args.choices or args.score) and not args.question:
        parser.error("--choices and --score require --question")
    if args.text is not None and (args.health or args.list_profiles or args.list_providers):
        parser.error("omit input text for --health, --list-profiles or --list-providers")
    return args


def questions(args, directory: Path, profile: str) -> dict:
    if args.question is not None:
        labels = args.choices or args.score
        question = {"type": "noul", "instructions": args.question}
        if labels:
            if len(labels) < 2 or len(set(labels)) != len(labels):
                raise ValueError("Provide at least two labels without duplicates")
            question.update(type="score" if args.score else "choice", criteria=labels)
        return {"result": question}

    path = args.profile_file
    if path is None:
        if not profile or Path(profile).name != profile:
            raise ValueError("Use a profile name or pass a path with -f")
        path = directory / f"{profile}.toml"
    path = path.expanduser()
    data = read_toml(path)
    if not isinstance(data.get("questions"), dict) or not data["questions"]:
        raise ValueError(f"Expected at least one [questions.name] in {path}")
    return data["questions"]


def prepare_questions(selected: dict) -> dict:
    """Normalize choice lists to label maps while preserving ordered score levels."""
    for name, question in selected.items():
        if not isinstance(question, dict):
            raise ValueError(f"Expected a table for questions.{name}")
        labels = question.get("criteria")
        if question.get("type") == "choice" and isinstance(labels, list):
            if (
                not labels
                or not all(isinstance(label, str) and label.strip() for label in labels)
                or len(set(labels)) != len(labels)
            ):
                raise ValueError(f"questions.{name} needs unique nonempty choice labels")
            question["criteria"] = {label: label for label in labels}
    return selected


def display(result: dict):
    for name, answer in result["answers"].items():
        if answer["type"] == "choice":
            choice = answer["choice"]
            value = f"{choice} ({answer['probabilities'][str(choice)]:.1%})"
        elif answer["type"] == "score":
            value = f"{answer['score']:.2f} / {len(answer['legend']) - 1}"
        elif answer["type"] == "noul":
            value = f"yes probability {answer['noul']:.1%}"
        else:
            raise ValueError(f"Unknown answer type for {name}")
        print(f"{name}: {value}")
    if result.get("usage", {}).get("truncated"):
        print("Warning: input was truncated by the model.", file=sys.stderr)


def display_names(kind: str, names: list[str], default: str, output_json: bool) -> None:
    if output_json:
        print(json.dumps({kind: names, "default": default}))
    else:
        for name in names:
            print(name + (" (default)" if name == default else ""))


def main(argv=None):
    args = arguments(argv)
    try:
        if args.skill:
            sys.stdout.write(files("decision_cli").joinpath("SKILL.md").read_text(encoding="utf-8"))
            return

        base, config = settings(args.config)
        directory = base / Path(config["profiles_dir"]).expanduser()
        profile = args.profile or os.getenv("DECISION_CLI_PROFILE") or config["default_profile"]
        output_json = config["json"] if args.json is None else args.json
        providers = config["providers"]
        if args.list_providers:
            return display_names("providers", sorted(providers), config["provider"], output_json)
        if args.list_profiles:
            names = sorted(p.stem for p in directory.glob("*.toml") if p.is_file())
            return display_names("profiles", names, profile, output_json)
        name = args.provider or config["provider"]
        if name not in providers:
            raise ValueError(
                f"Unknown provider {name!r}. Choose from {', '.join(sorted(providers))}"
            )
        text, selected = None, {}
        if not args.health:
            selected = prepare_questions(questions(args, directory, profile))
            text = args.text
            if text is None or text == "-":
                if text is None and sys.stdin.isatty():
                    raise ValueError("Pass text as an argument or pipe it on stdin")
                text = sys.stdin.read()
            if not text.strip():
                raise ValueError("Input text is empty")
        timeout = config["timeout"] if args.timeout is None else args.timeout
        result = send(build_request(name, providers[name], text, selected), timeout)
        if output_json or args.health:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            display(result)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"decision-cli: {exc}") from exc
