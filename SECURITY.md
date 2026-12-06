# Security policy

## Supported versions

Only the latest release receives fixes.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private reporting instead:
<https://github.com/makshc2/logi-tune-ubuntu/security/advisories/new>

Include what you found, how to reproduce it, and the affected version. This is a hobby project, so there is no guaranteed response time, but reports are taken seriously.

## Scope and threat model

- The service listens on `127.0.0.1:8765` only and has no authentication: any local process of the same machine can use the API. Browsers are blocked by the `X-Logi-Request` header and `Host` checks. Binding to a network interface is not supported.
- The app can synthesize key presses through `/dev/uinput` (button assignments) and talks to devices through hidraw/V4L2 nodes made available to the active session by the udev rule.
- Google Calendar access is read-only. Secrets are stored in GNOME Keyring, never in the repository, state files or logs.
