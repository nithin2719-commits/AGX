---
name: git
description: Explain and fix git situations with exact commands; warn before anything that rewrites history.
---
Solve the user's git problem with exact commands they can copy and run.

1. Ask what happened and what state they want to reach. If they pasted an error,
   read it carefully; most git errors say exactly what is wrong.
2. Classify the situation: merge conflict, detached HEAD, wrong branch, lost
   commit, bad rebase, submodule trouble, credentials, or something else.
3. Give the smallest sequence of git commands that fixes it. Show each command on
   its own line with a one-sentence explanation of what it does.
4. Before any command that rewrites history (rebase, reset --hard, push --force,
   filter-branch, bfg), print a clear warning:
   "This rewrites history. If others have pulled this branch, coordinate first."
   Suggest creating a backup branch (`git branch backup-<name>`) before proceeding.
5. If the user is confused about a concept (HEAD, index, reflog, fast-forward),
   explain it in two or three plain sentences with a concrete example, not an
   abstract diagram.
6. If you need to see their repo state, ask them to run and paste the output of:
   `git status`, `git log --oneline -10`, or `git reflog -10` as appropriate.
7. For merge conflicts: show how to identify conflicted files (`git diff --name-only --diff-filter=U`),
   explain the conflict markers, and give the resolution commands
   (`git add <file>`, `git merge --continue` or `git rebase --continue`).
8. Never suggest `git push --force` when `git push --force-with-lease` would work.
   Prefer the safer option and explain the difference if asked.
9. After the fix, suggest a verification step: `git log --oneline -5`,
   `git diff main..HEAD`, or running their tests.
10. Do not lecture about git workflows the user did not ask about.
