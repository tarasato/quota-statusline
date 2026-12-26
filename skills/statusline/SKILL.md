---
name: statusline
description: Turn the quota-statusline status line on or off.
argument-hint: on | off
disable-model-invocation: true
---
In Claude Code run `python3 "${CLAUDE_PLUGIN_ROOT}/plugin_setup.py" <on or off>` (use `python` when there is no `python3`). The argument given was: "$ARGUMENTS"; with none, use `on`. Then tell the user in one line what it printed.

In Codex there is nothing to run, the user chooses the line. Tell them: type `/statusline`, then "Choose a status line provider", then "Quota: limits with a countdown, context, cost". "Default status line" turns it off.
