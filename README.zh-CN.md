# 忆笺 · Folio Memory

**v0.2.0 实验预览 · 项目作者与维护者 十六夜 · [English](README.md)**

本项目早期派生自 [鱼的记忆](https://github.com/Yuuyuko-uu/dsh-fish-memory)，原作者 **Yuuyuko-uu**。后来将存储、增量导入、引文核对、检索与授权拆开重构，形成可独立运行的 Python 核心。包内未附原插件、真实档案或宿主账号。

**源码公开，限非商业用途。** 项目有权授权的贡献采用 [PolyForm Noncommercial 1.0.0](LICENSE)，不属于 OSI 开源。该许可也限制一般商业使用，列有机构例外，不能保证阻止所有形式的原样转卖。上游原有权利不受新增限制，详见 [NOTICE](NOTICE)。本版建议只用虚构数据试验。

## 可选的心迹归档

不装归档模块，核心仍能独立运行。只运行归档模块也不需要核心。默认关闭。以下命令在临时目录里演示虚构记录的归档、跳过、追加、导出与恢复。

```sh
python -I -B -X utf8 extras/archive/archive.py demo
```

[安装、暂停、恢复和移除](extras/archive/README.md) · [变更记录](CHANGELOG.md)

归档由可信调用端按需触发。没有安装后台服务、定时任务或 DSH 插件。归档内容不会自动变成拾页里的事实。

## 三步体验

在解压目录运行。Windows 可将 python 换成 py，Linux 可换成 python3。需带 SQLite 的 CPython，核心曾在 Windows 3.15.2 与 Linux 3.12.16 验证，3.11 未验证。无需安装扩展包、登录或访问模型。

```sh
python -I -B -X utf8 core/fast/suite.py demo
python -I -B -X utf8 core/bounds.py
python -I -B -X utf8 core/handoff.py
```

首条命令演示重复导入、两条连接独立承接、版本引文校验、撤权与恢复，完成时显示引擎标识 `PASS 11.0-internal`。后两条检查损坏与限额、在途撤权和版本变化，最后应看到四组 False 和无关文件未变。不要使用关闭断言的优化模式。

想自己提问，可在**仅自己可访问的空白测试环境**中指定一个尚不存在的演示目录。

```sh
python -I -B -X utf8 core/fast/suite.py init folio-sample
python -I -B -X utf8 core/fast/suite.py chat folio-sample
```

试问「枫桥灯的颜色呢？」再问「材质呢？」。空行退出，随后可演练备份与恢复。

```sh
python -I -B -X utf8 core/fast/suite.py backup folio-sample
python -I -B -X utf8 core/fast/suite.py restore folio-sample
python -I -B -X utf8 core/fast/suite.py chat folio-sample --restored
```

## 怎么接入

“心迹”指完整原始档案，“拾页”指经审核的常用记忆。这里只演示从可信结构化记录到可核验的证据。没有自由聊天自动抽取，也不会自动接管旧库。

入口 `core/fast/folio10.py` 提供 API 1。宿主先认证用户、助手、工作区、项目、记忆主体和时点。每个范围使用独立受保护目录。由 `Store.ingest` 核对来源字节，保存返回的新状态与检查点。由 `Host.approved` 限时开放查询，仅向模型暴露问题参数。证据只作资料，缺证或歧义时应澄清。用 `Store.evidence` 核对引文，`Host.revoke` 撤回授权。已经展示的内容无法收回。

检索依赖有限的中文标签。长期召回、人格连续性与真实迁移效果尚未证实。另行测试过官方 DSH SDK 0.3.0-rc.3 和 rc.4 的合成只读调用。未验收完整桌面或 Web，本包不含宿主插件。迁入前须先做独立备份、验证恢复并在只读副本或沙盒中检查归属，勿指向正式库。

升级时保留旧目录，在新目录验证。回退时停止测试进程，回到旧版本及其配套副本。卸载只需移除独立程序目录，另行管理演示数据。详见[安全边界](SECURITY.md)和[自愿反馈](CONTRIBUTING.md)。
