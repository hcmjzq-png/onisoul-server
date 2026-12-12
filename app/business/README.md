# 玩法代码索引

[返回首页](../../README.md) · [服务启动和注册](../main.py) · [接口清单](../../config/manifests/api_contract.tsv)

从一个游戏请求向下查时，先在 [注册表](registry.py) 中确认处理器，再检查它使用的 [配置表](../tables.py) 和 [状态层](../state/)。部分接口只有占位处理，具体行为以注册入口和对应测试为准。

| 想了解的功能 | 从这里读起 |
| --- | --- |
| 登录、建角、初始状态 | [玩法入口](gameplay.py) · [身份校验](../auth.py) |
| 城下町和生产 | [建筑操作](city_services.py) · [生产结算](production_rewards.py) |
| 武将和卡组 | [武将强化](character_powerup.py) · [进化](character_evolution.py) · [编队](decks.py) |
| 物语、任务和奖励 | [物语引擎](story_quest.py) · [奖励规则](story_rewards.py) · [进度](progression.py) |
| 战斗 | [战斗规则](combat_rules.py) · [讨伐](raid_battles.py) · [大合战](gigantic_raids.py) · [普通合战](normal_vs.py) |
| 社交和邮件 | [好友](social_services.py) · [包裹](social_inbox_services.py) · [邮件](mailbox.py) |
| 资源与交易 | [库存](production_inventory.py) · [资源市场](resource_auction.py) |
| 兼容规则 | [兼容层](local_compat/) · [接口默认处理](placeholders.py) |

## 阅读边界

- 协议清单描述请求和响应结构。接口是否接入、玩法是否完整、客户端能否呈现需要分别判断。
- 原版规则缺失时，部分模块使用显式的服务端策略。例如[月签到](account_daily_policy.py)定义了当前奖励安排。
- 本地测试专用的处理器与正常玩法分开注册。请保留现有身份检查和环境限制。
