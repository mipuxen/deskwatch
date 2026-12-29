# Security

## What deskwatch promises

deskwatch is built to be safe to run on any machine:

- **Read-only.** It reads files and system counters. It never writes, deletes or changes anything. The git panel only runs
  `git status` and `git log`, with optional locks off (not even the index is rewritten) and with the repository's own fsmonitor and hooks
  settings switched off.
- **Offline by default.** Nothing connects to anything, and the servers panel only reads the system's list of listening sockets. The
  one exception is the GitHub panel, which stays off until you start deskwatch with `--github`. Then it sends one fixed, read-only
  query to `https://api.github.com/graphql` every 2 minutes and contacts no other host (redirects are refused; a proxy you set in
  `HTTPS_PROXY` is used, and sees only an encrypted connection to that host). Its token comes from
  `GH_TOKEN`, `GITHUB_TOKEN` or `gh auth token`, is checked to look like a token, is kept in memory only, and never appears on
  screen or in an error message.
- **Safe output.** Text that comes from files, processes or repositories is stripped of control characters before it is drawn, so a
  hostile file or branch name cannot inject terminal escape sequences.
- **Bounded work.** Logs are read incrementally with size caps, symlinks are not followed, git calls have timeouts, and every panel runs on its own thread.
- **Data-only languages.** Language packs are JSON data that is validated when loaded (small, regular file, known keys, short texts, only simple placeholders). They cannot run code.
- **No privileges.** The installer never uses `sudo`, and deskwatch never needs it.

If you find a way to break one of these, that is a security bug, and we want to hear about it.

## Supported versions

Only the latest release and the `main` branch get security fixes.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

1. Go to the repository's **Security** tab and choose **Report a vulnerability** (GitHub private vulnerability reporting).
2. Describe what you found, how to reproduce it, and what it affects. A short proof of concept helps.

If that button is not available, open an issue that says only that you have a security report and asks for a private way to send it. Do not put details in it.

You can expect an answer within a few days. Once a fix is released, the report can be made public and you will be credited if you want to be.

## Out of scope

- Problems that need an attacker who can already run commands as your user (deskwatch cannot be more privileged than you).
- Information that deskwatch shows you about your own machine, for example the process names on your listening ports.
