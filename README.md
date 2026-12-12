# OniSoul · 鬼武者魂服务端

为《鬼武者魂》原 PC 客户端实现的非官方兼容服务端。使用 Python 处理游戏请求，通过 MySQL 保存角色进度，也能提供登录页和游戏运行时请求的静态文件。

**[搭建服务端](docs/setup.md)　·　[玩法与代码索引](app/business/README.md)　·　[开发与测试](CONTRIBUTING.md)**

## 先看看能做什么

| 目标 | 从哪里开始 | 需要准备 |
| --- | --- | --- |
| 研究客户端请求和响应 | [协议清单](config/manifests/api_contract.tsv) 和 [协议检查](tools/contract_check.py) | Python 3.12 |
| 测试玩法逻辑 | [回归测试](tests/) 和 [测试说明](CONTRIBUTING.md) | Python 依赖、Node.js 22 |
| 启动游戏服务 | [搭建指南](docs/setup.md) | MySQL 8、匹配版本的配置表 |
| 连接游戏画面 | [资源目录和连接说明](docs/setup.md#连接客户端) | 自备 PC 客户端及相应资源 |

已有登录、角色存档、城下町建设、武将培养、物语战斗、好友与包裹等功能。部分玩法仍使用兼容规则，部分接口只返回客户端能解析的数据结构。**接口能响应，不代表玩法已经完整还原。**

仓库包含服务端代码、数据结构、协议清单、部分网页和测试样本。完整游戏客户端、配置表和资源包需要自行准备。请只使用有权使用的文件。

## 一分钟检查协议

在仓库根目录执行下面的命令。只用 Python 标准库，无需数据库或游戏文件。

```bash
python3 tools/contract_check.py
```

最后一行应为 `问题        0`。这项检查验证接口清单、调用关系和批次结构。要让游戏读写存档，继续按[搭建指南](docs/setup.md)配置数据库与资源。

## 项目结构

| 路径 | 内容 |
| --- | --- |
| [app/main.py](app/main.py) | 启动服务并注册玩法 |
| [app/transport](app/transport) · [app/protocol](app/protocol) | HTTP、静态文件和客户端数据格式 |
| [app/business](app/business) · [app/state](app/state) | 玩法规则、角色状态和事务 |
| [config](config/) | 服务端规则、接口定义和配置表清单 |
| [db](db/) | 首次建表及已有数据库的迁移脚本 |
| [assets/pc/web](assets/pc/web/) | 登录入口和兼容网页 |
| [deploy](deploy/) · [tools](tools/) | 可选的 systemd 模板、导表和校验工具 |
| [tests](tests/) | 自动测试和独立样本 |

发现问题时，请说明服务端版本、复现步骤、预期和实际结果。提交前请移除账号、地址、请求令牌及个人存档。
