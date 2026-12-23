# Security · 安全

Run locally with synthetic data under an unprivileged account. Use an owner-only directory on a local disk for each scope, ledger and backup. SQLite data is not encrypted here. Do not share writable directories with untrusted processes. Do not expose administrative operations, the internal worker protocol or a shell to a model. Fail closed when authentication, source checks or permissions are unavailable.

Keep the trusted checkpoint outside the store. Restore only into a new directory from a verified backup. Never restore an old authorization ledger as a way to regain access. Stop workers and reauthorize after changing scope, version or time. Revocation cannot retract previous disclosures. A lookup check does not secure subsequent delivery by the host.

Use GitHub's private vulnerability reporting only if the repository offers it. If no private channel is available, request one without technical details. Never post exploit details, personal data, filesystem paths, raw logs, credentials, account IDs, databases or real prompts publicly.

本版不提供加密、身份认证服务或真实库迁移工具。确认本地目录权限，使用合成数据。漏洞仅通过已启用的私密渠道报告，没有渠道时只请求开通，勿公开细节。
