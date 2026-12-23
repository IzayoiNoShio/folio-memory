# Archive component · 来源与边界

- archive.py implements a local snapshot journal, a one-shot scanner, verification, export and recovery.
- test_archive.py uses fictional byte buffers and dedicated temporary processes. reviewed.py in the full suite is a fictional trusted-host example for the sibling API 1.
- These files and the archive guide are new AI-assisted project contributions based on the behavioral requirements and the published Folio Memory v0.1.0 interface. A previous one-shot checkpoint problem informed the requirements. No prior watcher implementation, private input, host plugin, third-party script or external test corpus is included in this component.
- License for project contributions: PolyForm Noncommercial 1.0.0. Preserve the accompanying LICENSE and NOTICE. Historical upstream license texts apply to their respective materials. The standard library, SQLite and operating system APIs are supplied by the operator. No runtime, binary, package manager or network dependency is distributed.
- 本组件依照任务行为要求和公开接口另行实现。使用系统提供的 CPython 标准库、SQLite 及 Windows 文件属性接口。未复制旧守护实现。组合示例使用虚构审核对象，不能证明真实客户端兼容。
