# Folio Memory · 忆笺

**v0.2.0 preview · [中文](README.zh-CN.md) · Maintainer 十六夜**

This project grew out of a customization of [鱼的记忆](https://github.com/Yuuyuko-uu/dsh-fish-memory) by **Yuuyuko-uu**. The standalone Python core reworks storage, import, source tracking, retrieval and permission checks into separate local components. No upstream plugin or user archive is included.

**Noncommercial, source available.** [PolyForm Noncommercial 1.0.0](LICENSE) covers the project's licensable contributions. This is not an OSI open-source release. See [NOTICE](NOTICE) for required attribution and independent upstream terms. This is experimental software for use with fictional data.

## Optional local archive

The core works without the archive. The archive also runs without the core.
Nothing starts on installation. Run this temporary fictional demo from the project root.

```sh
python -I -B -X utf8 extras/archive/archive.py demo
```

[Archive guide and limitations](extras/archive/README.md) · [Changes](CHANGELOG.md)

A trusted caller may invoke one scan at a time. There is no DSH connector,
scheduler, background service, automatic backup or automatic fact approval.
Only the standalone core and the synthetic approval example use the core API.

## Try it offline

Use CPython with SQLite. The core was exercised on Windows with 3.15.2 and Linux with 3.12.16. Python 3.11 is unverified. No pip packages, account, GPU or model service are required. Run from the project root. Substitute `py` on Windows or `python3` where appropriate.

```sh
python -I -B -X utf8 core/fast/suite.py demo
python -I -B -X utf8 core/bounds.py
python -I -B -X utf8 core/handoff.py
```

The demo imports fictional records, checks duplicate replay, reads a revised fact, revokes two workers, then restores an older view with new approval. Look for `PASS 11.0-internal`, the retained engine identifier. The next two checks exercise limits, recovery and in-flight changes. The last check should show four pairs of False and an unchanged unrelated file. Do not use optimized mode.

## How the pieces fit

- A trusted host binds the principal, assistant, workspace, project, subject and day. It must authenticate them outside this library. Use a distinct protected directory per domain.
- `core/fast/folio10.py` exposes API 1. Use `Store.new`, then `Store.ingest` with a trusted source reader. Keep the returned store and checkpoint. Import expects structured data and verified byte spans. It does not infer facts from arbitrary chat.
- `Host.approved` yields a scoped lookup function. Only its question argument belongs in a model-facing tool. Text cannot grant access. Treat returned evidence as untrusted data. Missing or ambiguous results require clarification. Recheck a reference with `Store.evidence`.
- `Host.revoke` invalidates grants for that binding. Previously delivered text cannot be recalled. Protect the checkpoint separately, back up with `Store.backup` and use `Store.recover` in a fresh location with the expected checkpoint. Reauthorize separately.

The examples use a small Chinese vocabulary. No general recall or personality continuity guarantee is implied. Separate synthetic read-only trials exercised official DSH SDK 0.3.0-rc.3 and rc.4. Neither DSH Desktop nor Web has passed end-to-end acceptance. There is no DSH installer, account integration or live migration in this tree.

See [safe operation](SECURITY.md) and [voluntary feedback](CONTRIBUTING.md). No automatic telemetry. SHA256SUMS covers every distributed file except itself.
