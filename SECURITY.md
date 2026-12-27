# Security Policy

Battery Manager is a community-maintained Home Assistant custom integration. It
runs entirely locally, ships no external Python dependencies, and makes no cloud
calls. This policy is scoped to what a small open-source project can realistically
promise.

## Supported versions

Only the latest published GitHub release (installed by HACS) is
supported. Please reproduce any report against the current version before filing.

## Reporting a vulnerability

**Please do not report security issues in public GitHub issues.**

Report privately via **[GitHub Security Advisories](https://github.com/danielr0815/battery-manager-ha/security/advisories/new)**.
Please include: affected version, steps to reproduce, and the impact you see.

As a single-maintainer project there is no guaranteed SLA, but reports are taken
seriously and acknowledged as soon as practical. Once a fix is available it is
merged to `main` and delivered in a new GitHub release through HACS. Updating
the default branch alone does not deliver the correction to release users.
If warranted, a GitHub Security Advisory accompanies the release. Reporters are credited unless they prefer to remain anonymous.

## Security-relevant design

- **Local processing** — planning runs in Home Assistant. Access to the
  instance, connected data sources and backups depends on your HA deployment.
- **File exports** — `export_hourly_details` and `export_learned_profiles`
  restrict resolved targets to `<config>/battery_manager/`. They accept
  `.txt` and `.json` files and reject public targets, a symlinked export
  root, paths through HA's `.storage`, hidden filenames and null bytes.
  An action without a user context writes a private file even when it
  requests a download.
- **Account-bound downloads** — with `download: true` and a user context,
  HA stores the export in a private registry. The authenticated WebSocket
  handler checks the requesting account is active and owns the export.
  Access expires one hour after creation. Restarting HA or signing in again
  does not extend that deadline. Legacy download paths are remapped away
  from `www/battery_manager`. Review existing files there separately.
- **Sensitive data** — plans and learned profiles can reveal household
  routines. Protect HA storage, [exports](README.md#debug-export), backups
  and downloaded copies. The download deadline does not delete copies.

## What this project does *not* have

To set honest expectations, there is currently **no** bug-bounty program, no
formal CVSS SLA, and no Bandit/Safety/fuzzing security pipeline. CI runs ruff,
Home Assistant `hassfest`, HACS validation, and the test suite. Dependabot keeps
the GitHub Actions current.

## User best practices

- Keep Home Assistant updated and do not expose it directly to the internet
  (use a VPN or Nabu Casa).
- Keep regular configuration backups.
- Remove the configuration entry in Home Assistant before deleting integration
  files. Entry removal clears its runtime and learning stores, quality counters,
  feed-in booking, supply handover and operating archive. Account-bound downloads
  have their own expiry. Review exported files, Recorder history, backups and
  copies separately. See the [storage inventory](docs/anforderungen/01-anlage.md#ablagen-und-eigentümer).
