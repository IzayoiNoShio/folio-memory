# Folio Archive · 可选心迹归档

忆笺 · Folio Memory，维护者十六夜。忆笺早期派生自 [鱼的记忆](https://github.com/Yuuyuko-uu/dsh-fish-memory)，原作者 Yuuyuko-uu。本模块另行实现按来源分块归档、持久检查点及独立恢复。项目贡献采用 PolyForm Noncommercial 1.0.0，详见随附 LICENSE 与 NOTICE，上游原有权利保留。

**用途** 由可信宿主在新消息批次落盘后或定时调用一次，自动记录专用收件目录中的文件版本。独立运行只需 Python 标准库与 SQLite。归档、备份、审阅后导入拾页是三项独立操作。没有监听端口、遥测、付费接口、系统服务或计划任务。

**状态** 实验组件。仅使用虚构文件，未连接 DSH NEXT、官方桌面或 Web，也未验证实际用户权限和人格连续性。不要指向现有聊天目录、真实记忆或正在运行的插件。Windows 使用系统自带的只读文件属性接口查询 ChangeTime。未验证非本地文件系统。

## 先体验

进入包含 archive.py 的目录。Windows 可把 python 换成 py，Linux 可换成 python3。先试这两条，均使用临时目录。

```sh
python -I -B -X utf8 archive.py demo
python -I -B -X utf8 test_archive.py
```

第一条模拟新建、再次启动、追加、导出、备份和恢复。第二条做合成故障测试，含专用测试子进程突然退出。测试到的读取字节是源文件正文计数，不包括目录、元数据、数据库和系统缓存。

## 一次建立，反复扫描

在仅自己可访问的本地测试目录内操作，程序目录与数据目录分开。以下假设当前目录含 archive.py，父目录为私有测试目录，尚不存在 vault。也可以在私有测试目录里用脚本绝对路径替代 archive.py。五段域依次代表账号、助手、工作区、项目和记忆主体。每一段使用小写字母开头的英数字，最多 24 位。域名是可信宿主提供的约束，不能代替登录或文件权限。

```sh
python -I -B -X utf8 archive.py init ../vault --domain lab/birch/stage/gallery/house
```

将自制的虚构文本存入新建的 ../vault/inbox/s1--garden.log。推荐宿主先写入 .tmp，关闭后原子改名。一次扫描一个目录，不递归。下面这条命令可以运行两次，也可以由已获授权的外部调度器调用。默认不调度。

```sh
python -I -B -X utf8 archive.py once ../vault --domain lab/birch/stage/gallery/house
```

- 统计输出只含计数。退出码 0 表示成功，1 表示暂停、访问或配置等整体错误，2 表示部分来源失败。其他源可以先完成，失败来源下轮重试。遇到损坏先停用并核对备份。不要用新空库覆盖旧库。
- 来源 ID 由可信生产者分配，格式如 s1.log 或 s1--garden.log。ID 为小写字母开头的 1–30 位小写英数字。可选别名为 1–40 位小写英数字、下划线或短横线。同 ID 改别名保留来源。相同 ID 同时出现两个文件则拒绝该来源。更换 ID 记录为原来源缺席和新来源，绝不猜测合并。不同域分别建库，不跨域共用块。
- 每源上限 128 MiB。大流建议由生产者分批交付带新 ID 的不可变片段。变化时重读该来源以发现中间改写，按 64 KiB 定块，同域相同块复用。末块的小改动仍可能重复占用部分空间。空文件、截断、更名与缺席保留独立观察记录，不删除原文。只能保存被观察到的版本，两个扫描之间出现又消失的文本无法追回。
- 同一来源的正文块和状态在一个 SQLite 事务内提交。时间戳相同也比较文件身份、长度与系统变更时间，缺变更时钟时保守重读。无法保证察觉被伪造或粒度过粗的所有元数据。用 audit 替代 once 强制重读当前来源，可能新增版本。用 verify 单独检查已存内容并打印校验点，校验点需独立保管。哈希链不构成签名，未外存可信检查点时无法排除整个数据库被替换或尾部回滚。
- 只在可信本地目录使用。拒绝普通符号链接、重解析路径与多硬链接来源。没有抵抗恶意同账号进程换路径的保证。存储、备份与导出均为明文。运行前确认操作系统的目录访问限制，不在共享或同步目录运行。不得向模型暴露命令行、路径、审批和域参数。

## 导出、暂停、备份、回退

```sh
python -I -B -X utf8 archive.py verify ../vault --domain lab/birch/stage/gallery/house
python -I -B -X utf8 archive.py export ../vault --domain lab/birch/stage/gallery/house --file ../example.jsonl
python -I -B -X utf8 archive.py backup ../vault --domain lab/birch/stage/gallery/house --file ../example.snapshot
python -I -B -X utf8 archive.py pause ../vault --domain lab/birch/stage/gallery/house
```

目标文件必须尚不存在且在库外。导出首行为 folio.archive.1、域和库标识，随后为按序号排列的事件和对应分块。按 sequence 分组，按 index 从 0 开始解码 Base64 后拼接，核对 bytes 和 sha256。missing 指当次缺席。observed_ns 是观察时间，不代表人类发言时间。导出可能包含全部原文、文件名和域信息，严禁提交至仓库或反馈渠道。

backup 单独执行，输出快照摘要。将摘要另存于可信位置。下面的 PIN 替换为摘要。恢复只接受新目录，创建空收件箱并保持暂停。单独恢复宿主原始来源并核对范围后才能继续扫描，否则缺失来源会被记录为缺席。不要并行启用同一备份的两条分支。

```sh
python -I -B -X utf8 archive.py restore ../clone --domain lab/birch/stage/gallery/house --file ../example.snapshot --pin PIN
python -I -B -X utf8 archive.py resume ../clone --domain lab/birch/stage/gallery/house
python -I -B -X utf8 archive.py verify ../clone --domain lab/birch/stage/gallery/house
```

pause 持久阻止后续扫描、读取、导出、备份及组合导入。正在提交的单源事务可能先完成。暂停不会撤回已导出数据或先前获批的事实。卸载时先停止外部调用，暂停库，移除可选程序目录即可。保留数据与备份。核心未变，可直接回到原版本的独立目录。不要将任何实库纳入代码目录。

## 可选审核入口

完整候选中可运行 `python -I -B -X utf8 reviewed.py`。使用同包 API 1、新建的合成库和虚构宿主，独立归档小包无需此脚本。仅当可信宿主针对库、序号、版本校验值与同一域明确返回已审核 Capture 时才调用 Store.ingest。只接受最新已观察的单条、完整匹配的结构化 UTF-8 快照，上限 65,536 字节。不会解析通用聊天或自动认可日志中的身份。首次提交与重放使用相同流和位置。宿主应保管返回的核心检查点并单独管理授权撤销。两个库没有分布式事务。

接入真实宿主前，先证明独立用户与助手绑定、消息角色、原始消息 ID、版本、时序和撤权通道。仅向独立收件箱投递已授权的不可变合成片段。完成只读旁路、停写冲突检查、备份恢复与卸载演练，再单独批准真实数据范围。不能把计划任务、引用或工具消息当作用户授权。

## English quick start

Run `python -I -B -X utf8 archive.py demo` and `python -I -B -X utf8 test_archive.py`. The CLI runs one scan per invocation. A trusted host supplies a dedicated local inbox and a five-part domain. Only use fictional data in owner-only directories. Changed files are reread, unchanged files normally skip payload reads, and audit forces a scan. Capture is observational, not a guarantee that transient versions were retained. Backups and exports are explicit plaintext operations. No live DSH integration, authentication service, automatic approval or background job is included. Stop external invocations, pause the vault and remove the optional code to uninstall. Keep the vault and backups outside the code directory.
