# Neo4j credential rotation (2026-12-18)

Sandbox only. **Production has not been changed, restarted or interrupted.** No password appears in this report, in any log, or in any tracked file.

## Status
| Step | State |
|---|---|
| Find every place the credential is read or written | done |
| Take it out of tracked source | **done in the sandbox** (uncommitted) |
| New strong credential generated | done: `state/neo4j.pass`, mode 600 in a 700 folder, untracked, 43 random characters (`secrets.token_urlsafe(32)`) |
| Leak tests | done: 20 tests |
| Rotation proven against a real Neo4j | done on a throwaway instance, not on your database |
| **Production database rotated** | **not done: needs your separate approval** |
| **Production code and config updated** | **not done: same** |
| Old password still valid in production | **yes, until the step above** |

## Where the credential was
| File | Use | Now |
|---|---|---|
| `dashboard.py` (graph stats) | literal in the driver call | reads it from the private file or `NEO4J_PASS`; with none, the graph shows as off and nothing connects |
| `graph/memory.py` | default value of `NEO4J_PASS`; also a personal home path in an error message | same lookup; refuses to start with a clear message; path removed |
| `graph/docker-compose.yml` | `NEO4J_AUTH` literal | `${NEO4J_PASS:?…}`: compose will not start without it |
| `up.sh` | printed it; started compose | prints where the file is; passes the file's value to compose; does not invent a password |
| `HOWTO.md` | printed it | names the file |
| Environment and config | `NEO4J_*` variables and `config.env` | none set anywhere on this machine (checked by name, values not read) |
| Git history | 7 commits | **unchanged** (see exposure) |

New: `agx_env/core/credentials.py` (lookup; refuses a file other users can read), `scripts/neo4j_credential.py` (`status`, `init`, `backup`, `check`, `rotate`), `.gitignore` entries for `*.pass` and `graph/.env`.

## Evidence
- **Throwaway Neo4j 5.26** (own data folder, `127.0.0.1` only, removed afterwards), started with the old password, as production's database is:
  1. new password refused before rotation; 2. `rotate` backs up, signs in with the old one, changes it with a parameterised `ALTER CURRENT USER SET PASSWORD` (the passwords never appear in a query text), then confirms the **new signs in and the old is refused**; 3. the dashboard's graph stats and `graph/memory.py` (write a fact, read it back) authenticate with the new password; 4. a group- or world-readable password file is refused; 5. modes are 700/600; 6. a search of the server log and every command output for either password found nothing.
- **Tests:** `tests/test_credentials.py`, 20 tests. The old value is recognised by its SHA-256 digest, so the test file does not contain it; four literal-password patterns are also scanned across every tracked file, and a self-test plants each form to prove the scanner catches it (checked: all four caught).
- Full suite: see the final report.

## Remaining exposure
1. **The old password still works** on any database still using it, and **production code still contains it**. Rotation stays open until the runbook below is approved and run.
2. **Git history** (7 commits) and the **public GitHub repository** still hold it. Rotation makes it harmless; it does not remove it. Rewriting public history needs a force-push and breaks every clone: not done, your call.
3. Any other clone, fork or cache of the repository holds it too.
4. The new password lives only in `state/neo4j.pass` (private). Anyone who can read your files as you can read it; the file mode only stops other users.
5. `docker compose up` on an **existing** volume ignores `NEO4J_AUTH`; only `rotate` changes an existing database.

## Production runbook (not run; each step that touches production needs your approval)
1. **Backup** (read-only): `python3 scripts/neo4j_credential.py backup` in `~/agent-team`.
2. **Code first.** Copy the changed files (`dashboard.py`, `graph/memory.py`, `graph/docker-compose.yml`, `up.sh`, `agx_env/core/credentials.py`, `scripts/neo4j_credential.py`, `.gitignore`) into production. The running dashboard keeps its old code until restarted, so nothing changes yet.
3. **Credential.** Move the prepared `state/neo4j.pass` into `~/agent-team/state/` (mode 600), or `init` there.
4. **Start Neo4j** if it is not running (the Docker daemon was not running when checked), with the password from the file.
5. **Rotate:** `NEO4J_OLD_PASS=… python3 scripts/neo4j_credential.py rotate` (type the old value into the environment yourself; it is not in this report). It stops without changing anything if the old password does not sign in.
6. **Restart the dashboard service** (this interrupts the live AGX for a moment) and run `check`.
7. **Rollback:** the backup holds the previous compose file; to go back, run `rotate` in reverse with the two values swapped.
Between steps 5 and 6 the old dashboard code cannot sign in, so the graph panel shows "off" until the restart.
