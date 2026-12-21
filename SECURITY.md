# Security Policy

## Supported versions

Only the latest release and the current `main` branch receive fixes.

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Report them
privately through GitHub's
[private vulnerability reporting](https://github.com/Kyle3988/KUDOS/security/advisories/new)
(Security → Report a vulnerability). Include the version, platform, and a
reproduction if possible.

## What to know about local data

KUDOS is a local application and stores everything in the per-user config and
data directories (see the README). Be aware that:

- The optional API key is stored as plaintext in `settings.json` (`0600` file
  permissions on POSIX, but not encrypted).
- Chats, templates, notes, and memories are plain JSON files on disk.
- Model responses and tool calls are sent to whatever OpenAI-compatible
  endpoint you configure; KUDOS itself does not phone home.

## Prebuilt binaries

CI builds are unsigned PyInstaller executables. Download them only from the
official [GitHub releases](https://github.com/Kyle3988/KUDOS/releases) and
verify the attached `SHA256SUMS-*` file if you want to check integrity.
