# 参与开发

[搭建指南](docs/setup.md) · [玩法索引](app/business/README.md)

## 本地检查

从仓库根目录运行。建议 Python 3.12、Node.js 22 和 Git。依赖安装说明见[搭建指南](docs/setup.md)。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-local.txt pytest
.venv/bin/python tools/contract_check.py
.venv/bin/python -m pytest -q tests/ -ra
node --test tests/mailbox_web.test.cjs
```

默认使用独立样本。依赖外部游戏文件、特定操作系统或独立 MySQL 实例的用例会按环境跳过，`-ra` 会列出原因。请勿把日常存档或生产数据库作为测试数据。

## 修改玩法

- 从 [注册入口](app/main.py) 找到对应处理器。协议字段与类型由 [接口清单](config/manifests/api_contract.tsv) 描述，表清单见 [config/manifests](config/manifests/)。
- 说明规则依据。把原客户端能确认的行为、兼容实现和待验证假设分开。遇到未知字段或缺表时应明确返回错误。
- 状态变更经过 [状态层](app/state/)，不要绕过事务直接改存档。涉及扣费、领奖或跨角色操作时，补充失败回滚与重复请求测试。
- 同一份改动只解决一个问题。提交信息用简短的 `fix:`、`feat:`、`docs:` 或 `test:` 前缀，说明可观察的变化。

## 提交前

只暂存要公开的文件，检查暂存内容和路径。

```bash
git diff --cached --check
.venv/bin/python tools/check_public_config.py --staged
git diff --cached
```

服务器地址、私钥、口令、账号、存档、日志、个人工作记录与完整游戏资源请留在仓库外。使用示例配置、最小复现用例和合成数据。自动扫描只能识别部分模式，截图与二进制文件需单独检查。

向 `main` 发起 Pull Request，说明问题、解决办法、测试结果和未验证范围。请等待 `public-config` 与 `full-regression` 通过，由仓库维护者审核、验收并合并。
