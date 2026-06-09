# Amir's Local Git Workflow for Odysseus

This note explains how to use this local copy of Odysseus safely.

Repository path:

```powershell
C:\AI\Odysseus
```

## What origin means

`origin` is the name of the original GitHub repository:

```text
https://github.com/pewdiepie-archdaemon/odysseus.git
```

Think of `origin` as the public source project that this local copy came from.
It is useful for checking where the project came from, but it is not the place
to push normal local work.

## What myfork means

`myfork` is the name of Amir's own GitHub fork:

```text
https://github.com/abinmo3/odysseus.git
```

Think of `myfork` as Amir's personal copy on GitHub. This is where normal local
commits should be pushed.

## Why pushing to origin fails

Pushing to `origin` fails with a `403 permission denied` error because Amir does
not have write permission to the original repository.

That is normal. GitHub is protecting the original project from changes by people
who are not allowed to write directly to it.

## Why pushing to myfork works

Pushing to `myfork` works because `myfork` belongs to Amir's GitHub account.

The local `main` branch is set to track `myfork/main`, so a normal `git push`
from `main` should push to Amir's fork.

## Normal future workflow

Use this simple workflow for normal future changes:

```powershell
cd C:\AI\Odysseus
git status -sb
```

Review the changed files carefully.

Then stage only the files that belong in the commit:

```powershell
git add <files>
```

Create a commit with a clear message:

```powershell
git commit -m "clear message"
```

Push the commit to the current upstream, which should be `myfork/main`:

```powershell
git push
```

## Safety rules

- Do not use `git push --force`.
- Do not push to `origin`.
- Do not create a Pull Request unless Amir explicitly asks.
- Do not mix unrelated changes in one commit.
- Always show `git status -sb` before and after commit.

## Recovery and check commands

Use these commands when you need to confirm the setup:

```powershell
git remote -v
git branch -vv
git log --oneline -5
```

`git remote -v` shows the GitHub addresses for `origin` and `myfork`.

`git branch -vv` shows which remote branch the local branch is tracking.

`git log --oneline -5` shows the last five commits.

## Expected healthy status

A healthy status for this repository usually looks like this:

```text
## main...myfork/main
```

This means local `main` is connected to `myfork/main`.

## What [ahead N] means

If `git status -sb` shows something like this:

```text
## main...myfork/main [ahead 1]
```

it means the local computer has `1` commit that has not been pushed to the fork
yet.

If it says `[ahead 2]`, the local computer has `2` commits waiting to be pushed.

## What to do when [ahead N] appears

When `[ahead N]` appears, run:

```powershell
git push
```

Because local `main` tracks `myfork/main`, this should push the waiting commits
to Amir's fork.

## Instruction for future Codex sessions

Before modifying files, inspect:

```powershell
git status -sb
```

Keep changes focused. Commit only related files.

Push to the current upstream, which should be `myfork/main`.

Never attempt to push to `origin`.

Never open a Pull Request unless Amir asks.
