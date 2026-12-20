# decision-cli

A **profile** defines which questions to ask about a piece of text. A **provider** defines where to send them. You can add either in TOML and switch between providers without editing your profiles.

For example, the [email profile](src/decision_cli/defaults/profiles/email.toml) classifies a message, rates its urgency and checks whether the sender wants a reply in one request.

```sh
message='Invoice #42 is attached. Please confirm receipt today.'
decision-cli --provider local    -p email "$message"
decision-cli --provider gemini   -p email "$message"
decision-cli --provider typesafe -p email "$message"
```

All three use the same question names and display format. The predictions can differ. Here's a result from a local H2O-Lightning model.

```text
category: invoice (85.4%)
urgency: 1.89 / 3
reply: yes probability 88.5%
```

The CLI defaults to local inference. The two hosted commands send the message and profile questions to the selected [provider](#providers) and require an API key. Charges may apply.

## Install

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). Run this in the checkout.

```sh
uv tool install .
```

The package installs one command and uses the Python standard library. To update an existing installation, use `uv tool install --reinstall .`.

## Quick start

With a local decision endpoint running, try these commands.

```sh
decision-cli --health
decision-cli --list-providers
decision-cli --list-profiles
decision-cli "When does the train leave?"
decision-cli -p team "I was charged twice for my subscription."
printf '%s\n' 'Invoice 3328 is attached. Please reply today.' | decision-cli -p email --json
```

To ask a single question, pass the text before the list of options. Omit the text or pass `-` to read stdin.

```sh
decision-cli 'Please refund my order.' -q 'Is the customer asking for a refund?'
decision-cli 'The forecast calls for rain.' -q 'What is the topic?' -c weather sports finance
decision-cli 'Production is offline.' -q 'How urgent is this?' --score low normal high critical
```

Use `--json` for the provider's full response, including probabilities and token usage. Use `--no-json` for the short display. A choice shows the probability of the selected option, and a score shows the expected level index and the largest possible index.

## Agent skill

Run `decision-cli --skill` on its own to print the bundled [SKILL.md](src/decision_cli/SKILL.md). It works offline, skips configuration and leaves stdin untouched. To save it for an agent that reads `~/.agents/skills`, run these commands.

```sh
mkdir -p ~/.agents/skills/decision-cli
decision-cli --skill > ~/.agents/skills/decision-cli/SKILL.md
```

## Providers

| `--provider` | Default model | Required setup |
| --- | --- | --- |
| `local` | Model served by your System One endpoint | Run a compatible server at `http://127.0.0.1:8484` or edit `[providers.local]` |
| `gemini` | [`gemini-decision-2`](https://aistudio.google.com/docs/decisions-api) | Set `GEMINI_API_KEY` in the environment |
| `typesafe` | [`jev-1.16.0`](https://docs.typesafe.ai/models) | Set `TYPESAFE_API_KEY` in the environment |

Use `decision-cli --list-providers` to see the available names and the default. Both listing commands work offline, including with `--json`. Choose a provider with `--provider NAME` for one call or set `provider` at the top of `config.toml`. Setting an API key alone leaves the selection unchanged. A failed request exits with an error without trying another provider.

The local provider calls `POST /v1/systemone` with `state` and `questions`. Use `--health` to check `GET /health`. The endpoint and model run independently of the CLI.

```sh
decision-cli --provider local -p team "I forgot my password."
```

### Add a provider

Append a table to `~/.config/decision-cli/config.toml`. The name after `providers.` becomes the value of `--provider`. For example, to use a second System One server on your network, substitute its address here.

```toml
[providers.h2o]
endpoint = "http://192.168.1.50:8080/v1/systemone"
health = "http://192.168.1.50:8080/health"
```

```sh
decision-cli --provider h2o --health
decision-cli --provider h2o -p email "Please refund my order."
```

Only `endpoint` is required. The CLI posts JSON containing the text and a `questions` map. The service must return the same typed `answers` as [System One](https://docs.typesafe.ai/introduction/quickstart). A chat completions API would need an adapter.

| Setting | Meaning |
| --- | --- |
| `endpoint` | Full HTTP or HTTPS URL for decision requests, including the path |
| `health` | Optional URL for `--health`. The CLI sends a GET and prints the JSON object it receives |
| `input_field` | JSON field for the text. Defaults to `state`. Gemini uses `input` |
| `model` | Model identifier to send. Omit it when the server chooses the model |
| `api_key_env` | Name of the environment variable containing the key |
| `auth` | Use `bearer` for an Authorization bearer token, or give a header name such as `x-goog-api-key` |

Set `api_key_env` and `auth` together for authenticated providers. Use HTTPS for remote services and keep keys in the environment. The CLI reads the selected provider's key when needed. It omits the key on redirects and on health checks to a different origin.

Each table replaces the entire preset of the same name. This lets you redefine `local` or point a preset at a new service without inheriting credentials. Presets you leave out remain available.

## Settings

On first use, the CLI creates [`~/.config/decision-cli/config.toml`](src/decision_cli/defaults/config.toml) and editable starter profiles in the adjacent `profiles/` directory. It honors `XDG_CONFIG_HOME` and preserves existing profiles.

Put global settings first, followed by the provider tables. The default configuration includes all three presets.

```toml
provider = "local"
timeout = 30
profiles_dir = "profiles"
default_profile = "general"
json = false

[providers.local]
endpoint = "http://127.0.0.1:8484/v1/systemone"
health = "http://127.0.0.1:8484/health"

[providers.typesafe]
endpoint = "https://api.typesafe.ai/v1/systemone"
model = "jev-1.16.0"
api_key_env = "TYPESAFE_API_KEY"
auth = "bearer"

[providers.gemini]
endpoint = "https://generativelanguage.googleapis.com/v1beta/decisions"
model = "gemini-decision-2"
input_field = "input"
api_key_env = "GEMINI_API_KEY"
auth = "x-goog-api-key"
```

- `--config PATH` overrides `DECISION_CLI_CONFIG`, which overrides the default file. An explicitly selected config must exist. Relative profile directories resolve from the config file's parent directory.
- `--provider`, `--timeout` (seconds) and the JSON flags override the corresponding settings for one call.
- `-p NAME` overrides `DECISION_CLI_PROFILE`, then `default_profile`. Use `-f PATH` to read an individual TOML file instead. Edits take effect on the next call.

## Profiles

The [starter profiles](src/decision_cli/defaults/profiles) cover general intent, email triage, team routing and tool selection. To add a profile, save a file such as `~/.config/decision-cli/profiles/support.toml` and run `decision-cli -p support "Please refund my purchase."`.

```toml
[questions.team]
type = "choice"
instructions = "Which team should handle this message?"
criteria = { billing = "Invoices and charges", support = "Technical issues", other = "Other topics" }

[questions.urgency]
type = "score"
instructions = "How urgent is the request?"
criteria = ["low", "normal", "high", "critical"]

[questions.refund]
type = "noul"
instructions = "Does the sender request a refund?"
```

- `choice` selects one label. Use a map when descriptions help distinguish categories. A list of unique labels also works. The CLI uses each label as its own description.
- `score` uses a list of levels ordered from lowest to highest, indexed from zero.
- `noul` returns the probability of yes, from zero to one.

## Development

```sh
uv run --locked --group dev pytest -q
uv run --locked --group dev ruff check src tests
uv run --locked --group dev ruff format --check src tests
uv run --locked --group dev mypy src tests
uv build
```

Tests use simulated responses and run offline. Presets live in [config.toml](src/decision_cli/defaults/config.toml). All providers share the [request builder](src/decision_cli/providers.py), profile handling and output formatting.
