# Changes · 变更

## v0.2.0 preview

- Adds an optional local one-shot archiver, synthetic tests, manual backup and verified restore. It maintains per-source progress across process starts. Changed sources are reread. No background service or third-party package is installed.
- Adds a synthetic, explicitly reviewed API 1 example. No DSH adapter is bundled or verified.
- Keeps the v0.1.0 core byte-for-byte. Existing installations need no migration. To opt out, omit extras/archive. Verify the original checksum list before removing optional files.
- 新增独立心迹归档，默认不启用。保留 v0.1.0 核心、许可和来源通知。备份与导入单独触发。未接管旧档案、计划任务或插件。
