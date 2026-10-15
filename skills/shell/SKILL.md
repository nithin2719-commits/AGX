---
name: shell
description: Write defensive, portable Bash scripts with strict error handling, quoting, and dry-run safety modes.
---
When the user asks for a shell script, bash automation, or command-line utility:

1. Safety-First Script Architecture
Always author bash scripts with strict defensive defaults:
- Start with #!/usr/bin/env bash on the first line.
- Immediately enforce set -euo pipefail to fail fast on errors, unassigned variables, and pipeline failures.
- Set IFS=$'\n\t' when splitting line records to prevent word splitting issues.
- Quote all variable references and command substitutions (e.g., "$var", "$(cmd)") to prevent globbing and word splitting.

2. Implement Dry-Run and Validation Guards
For scripts performing file modifications, deletions, or system changes:
- Add a --dry-run / -n flag that logs actions without executing destructive commands.
- Verify that target directories and required CLI dependencies exist before performing operations.
- Provide a usage/help function when arguments are invalid or when --help is supplied.

3. Test Non-Destructive Paths with run_code
Validate script syntax and execution behavior using run_code with the bash runtime:
- Run bash -n script.sh to check syntax without execution.
- Execute the script against dummy mock directories or harmless test inputs using --dry-run.
- Never run commands like rm -rf, mkfs, or destructive writes against user data in test runs.

4. Response Structure
Organize your response with:
- An overview of what the script does and any required command dependencies.
- The complete, production-ready script in a fenced bash code block runnable with /run 1.
- Demonstration of the dry-run output and standard execution syntax.
- Explanations of key safety patterns used (flag parsing, error traps, quoting).

5. Mistakes to Avoid
- Never omit set -euo pipefail in non-trivial scripts.
- Never use unquoted variables in rm, cp, mv, or path-based commands.
- Never write destructive commands without a dry-run safety switch.
- Do not use bash-specific arrays or syntax when writing POSIX sh scripts; specify bash in the shebang if bash features are used.
