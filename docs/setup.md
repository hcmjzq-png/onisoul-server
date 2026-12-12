# 搭建服务端

[返回首页](../README.md) · [开发与测试](../CONTRIBUTING.md)

以下命令在 Linux 的 Bash 终端中执行，从仓库根目录开始。示例只监听本机回环地址。先用空数据库和测试角色验证，避免误改现有存档。

## 1. 安装依赖

建议使用 Python 3.12 和 MySQL 8。先确认 `python3 --version`，再建立虚拟环境。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-local.txt
.venv/bin/python tools/contract_check.py
```

`requirements-local.txt` 包含数据库驱动、MySQL 的 RSA 认证支持和图片处理依赖。在 Linux 上编译 UnityPy 时如果提示缺少 `Python.h`，请安装与解释器版本匹配的 Python 开发头文件和 C 编译器。

## 2. 准备游戏文件

[清单](../config/manifests/)描述了表名、根键和接口字段。每张实际游戏表是单独的 JSON 文件，例如 `building.json` 的最外层必须有 `building` 键。请保持资源版本与客户端一致。

| 文件 | 默认位置 | 可覆盖的环境变量 |
| --- | --- | --- |
| 游戏配置表 | `assets/pc/tables/` | `ONI_TABLE_DIR` |
| 网页及登录素材 | `assets/pc/web/` | `ONI_PC_WEB_DIR` |
| 游戏资源包 | `assets/pc/bundles/` | `ONI_PC_BUNDLE_DIR` |
| 资源缓存 | `assets/pc/cache/` | `ONI_PC_CACHE_DIR` |

如果文件在仓库外，可在同一终端指定绝对路径。下例中的目录需要换成自己的位置。检查只读取文件，不复制资源。

```bash
export ONI_TABLE_DIR="$HOME/game-files/tables"
export ONI_PC_BUNDLE_DIR="$HOME/game-files/bundles"
.venv/bin/python tools/import_tables.py --source "$ONI_TABLE_DIR" --check-only --strict
```

若报告缺失或根键错误，先核对文件名、内容和版本。缺少相关表时，相应玩法可能无法加载。测试样本只覆盖特定场景，请勿将其当作运行数据。

## 3. 连接 MySQL

准备一个单独的 MySQL 账号和专用数据库。可由数据库管理员创建空库并在该库中导入 [schema.sql](../db/schema.sql)，然后只给服务账号所需读写权限。已有数据库请先备份，并逐项对照 [migrations](../db/migrations/) 确认适用的升级脚本。

完整设置见 [.env.example](../.env.example)。程序从进程环境读取配置，不自动读取 `.env`。下例中账号和库名仅作示例，密码在提示时输入。

```bash
export STUB_HOST=127.0.0.1 STUB_PORT=18080 AUTH_MODE=strict
export ONI_DB_HOST=127.0.0.1 ONI_DB_PORT=3306
export ONI_DB_NAME=game_db ONI_DB_USER=game_app
read -r -s -p 'MySQL password: ' ONI_DB_PASSWORD
echo
export ONI_DB_PASSWORD
```

保留严格认证，`STUB_DEBUG_LOGIN_KEY` 留空。`ONI_ENVIRONMENT`、`ONI_INSTANCE_ID`、`ONI_BUILD_ID` 是可选的环境标识，首次搭建可以全部留空。

## 4. 启动与检查

已经导入表结构时，运行以下命令。

```bash
.venv/bin/python -m app.main
```

首次搭建也可以用 `.venv/bin/python -m app.main --init-schema` 代替上面的启动命令。它会尝试创建指定数据库、导入表结构，随后继续提供服务。只在目标为新库且当前账号具有相应建库建表权限时使用。

打开第二个终端检查服务。

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18080/client/status
```

返回的 `service` 应为 `onisoul-stub`，`status` 应为 `up`。该接口只检查 HTTP 服务。数据库读写和资源加载需通过测试角色登录、进入主城、退出再登录来验证。结束前台服务可按 `Ctrl+C`。

## 连接客户端

原 PC 客户端通过预设域名请求登录页、游戏接口和资源。请在隔离测试环境中将客户端请求指向自己的服务端，保留原始 Host 请求头。不同版本的域名和资源布局可能不同。

如需转发，可在服务端所在机器使用 [HTTP 代理](../tools/proxy80.py)。下例仅供同机测试，80 端口需要绑定权限。检查端口占用后再启动。

```bash
.venv/bin/python tools/proxy80.py --host 127.0.0.1 --listen 80 --upstream 18080
```

回环地址只能在同一台机器访问。跨机器测试时请按实际网络独立配置受限的转发入口。旧客户端使用 HTTP，请勿复用真实账号密码或将数据库和调试入口暴露到公网。

需要后台运行时可参考 [服务模板](../deploy/onisoul-stub.service) 和 [代理模板](../deploy/onisoul-proxy.service)。先替换账号、工作目录、Python 路径和环境文件，确认本机的数据库服务名称。模板不会自动安装。

## 常见问题

| 现象 | 优先检查 |
| --- | --- |
| 健康检查连接失败 | 服务进程是否仍在运行，端口是否与启动参数一致 |
| 健康检查通过但登录失败 | 数据库名、账号权限、表结构，以及登录请求是否到达正确实例 |
| `stub has no assets` | 对应资源目录、文件名及客户端版本 |
| `no stub response` | 接口是否已实现、请求参数、当前角色状态及所需表 |
| 能登录但卡在场景切换 | 对照最后成功的请求、失败的资源和客户端日志，区分缺资源和缺业务实现 |
