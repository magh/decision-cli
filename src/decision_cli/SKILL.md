---
name: decision-cli
description: Use decision-cli to classify text, route a message, score it against ordered levels, or estimate a yes/no probability with a configured decision model.
---

# Make a decision about text

Use `decision-cli --json --list-profiles` and `decision-cli --json --list-providers`
to discover available names and defaults offline. A profile defines the questions.
The provider receives the input text and those questions.

Respect the user's choice of provider. The shipped `local` preset uses loopback,
but users can change any endpoint in `~/.config/decision-cli/config.toml`.
Check the selected endpoint when data must stay local. Use `--provider NAME` to
select a provider for one call. Avoid sending data to a different service on failure.

Use a named profile with `-p` or a TOML profile file with `-f` to ask several
questions in one request. Pipe long or arbitrary text through stdin.

```sh
printf '%s\n' 'Invoice attached. Please confirm receipt.' | decision-cli --json -p email
decision-cli --json -p team 'I was billed twice.'
```

For a single question, use `-q`. Place the input before `-c` or `--score` because
both flags consume a list of labels. Use at least two distinct labels.

```sh
decision-cli --json 'Please refund my order.' -q 'Is a refund requested?'
decision-cli --json 'The forecast calls for rain.' -q 'Which topic?' -c weather sports finance
decision-cli --json 'Production is offline.' -q 'How urgent?' --score low normal high critical
```

Read `answers.result` for a single question or `answers.<name>` for a profile.
Interpret each answer using its `type`.

- `choice` gives the selected label. Read `probabilities[choice]` for its probability.
- `score` gives a fractional index into the ordered `legend`, starting at zero.
- `noul` gives the probability of yes from zero to one. Apply a threshold only if the task defines one.

Check `usage.truncated` when present. If true, report that the model saw only
part of the input. On a nonzero exit, use stderr to diagnose the error.
For providers with a health URL, `decision-cli --provider NAME --health` checks readiness.
