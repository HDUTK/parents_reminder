# 父母微信定时提醒系统（parents_reminder）

基于 **GitHub Actions (Public 公开库 0 额度消耗) + Python + cron-job.org + PushPlus 好友消息** 构建的轻量级云端定时提醒系统。

无需本地电脑开机、无需父母注册账号、无需建群，通过 PushPlus「好友消息」将吃药、换药、复查等周期性提醒精准分别推送到父亲与母亲各自的个人微信；所有提醒规则集中在 `reminders.json` 中维护，内置网络重试、配置隔离与本人异常告警。

---

## 一、 系统核心运行原理

```text
[1. 定时唤醒] cron-job.org (按设定频率触发，免费不计入 API 额度)
       │  发送 POST 请求调用 GitHub workflow_dispatch API
       ▼
[2. 环境装载] GitHub Actions (ubuntu-slim 公开库 0 额度消耗，单次约 10 秒)
       │  拉取代码并一次性注入 ALL_SECRETS 加密环境变量
       ▼
[3. 规则匹配] core/scheduler.py 按北京时间 (UTC+8) 计算动态时间桶
       ├──▶ 匹配日期规则：daily / monthly(含2月月底兜底) / weekly / interval / once
       ├──▶ 匹配时间桶：支持 30 / 60 / 120 分钟动态宽度（防云端排队漏推/重推）
       └──▶ 当前时段无到期提醒 ──▶ 静默退出（零打扰）
       ▼
[4. 分别推送] core/notifier.py 按接收人分组（同一人同时段多条提醒自动合并）
       ├──▶ PushPlus 好友消息 (to=PUSHPLUS_TO_DAD) ──▶ 私发爸爸微信（内置 3 次重试）
       ├──▶ PushPlus 好友消息 (to=PUSHPLUS_TO_MOM) ──▶ 私发妈妈微信（内置 3 次重试）
       └──▶ 配置写错或推送失败 ──▶ 隔离错误并仅告警通知本人（支持 Server酱 兜底）
```

---

## 二、 仓库目录结构

```text
parents_reminder/
├── .github/
│   └── workflows/
│       └── remind.yml          # GitHub Actions 工作流（含时间桶与调试入参）
├── core/
│   ├── __init__.py             # 模块包标识
│   ├── config.py               # 密钥读取、reminders.json 解析与格式校验
│   ├── scheduler.py            # 北京时间、动态时间桶计算与 5 种周期匹配
│   └── notifier.py             # 适老化排版、PushPlus 好友推送（带重试）与本人告警
├── .gitignore                  # 忽略本地调试文件与 Python 缓存
├── remind.py                   # 主入口（参数解析、流程编排、失败隔离汇总）
├── reminders.json              # 提醒规则配置表（日后唯一需要日常编辑的文件）
├── requirements.txt            # 极简依赖清单（仅 requests）
└── README.md                   # 本维护手册
```

---

## 三、 时间设置与调度机制详解（核心必读）

系统通过 **「动态时间桶（`bucket_minutes`）」** 解决 GitHub Actions 云端启动排队延迟（通常 15 秒～3 分钟）导致的漏推问题。

### 1. 时间桶是怎么工作的？
脚本以北京时间 **`00:00`** 为起点，按 `bucket_minutes`（默认 `30` 分钟）把一天切成连续的区间：
* `bucket_minutes = 30` 时，区间为 `00:00~00:29`、`00:30~00:59`、……、`08:00~08:29`、`08:30~08:59`。
* 每次被 `cron-job.org` 唤醒时，脚本会计算**当前运行时间落在了哪个桶**，然后把 `reminders.json` 里**今天到期且 `time` 也落在同一个桶**的提醒全部发出去。

### 2. 三种常用频率配置对照表

| `cron-job.org` 触发频率 | `cron-job.org` Cron 设置（时区 `Asia/Shanghai`） | `bucket_minutes` | 时间桶覆盖示例 | 适合场景 |
| :--- | :--- | :---: | :--- | :--- |
| **每 30 分钟一次（默认推荐）** | 分钟：`0, 30`<br>小时：`7-22` | **`30`** | `08:00` 覆盖 `08:00~08:29`<br>`08:30` 覆盖 `08:30~08:59` | 需要精确到半点提醒（如 `08:30`、`20:00`） |
| **每 1 小时一次** | 分钟：`0`<br>小时：`7-22` | **`60`** | `08:00` 覆盖 `08:00~08:59` | 提醒都在整点，或接受 `08:30` 在 `08:00` 提前一起发出 |
| **每 2 小时一次** | 分钟：`0`<br>小时：`8, 10, 12, 14, 16, 18, 20, 22` | **`120`** | `08:00` 覆盖 `08:00~09:59` | 希望运行日志极简，提醒按大时段归拢 |

### 3. 为什么推荐在 `:00` / `:30` 触发，不推荐写成 `8:19`？
* **整点/半点触发（如 `08:00`）**：落在 `08:00~08:29` 桶的**最开头**，哪怕 GitHub Actions 排队延迟 20 分钟（`08:20` 才启动），依然稳稳在同一个桶里，**缓冲时间长达 29 分钟**。
* **非桶起点触发（如 `08:19`）**：虽然 `08:19` 也落在 `08:00~08:29` 桶内（正常情况下也能触发 `08:00` 或 `08:20` 的提醒），但它距离 `08:30` 只剩 10 分钟；一旦某天云端排队超过 11 分钟，就会滑进下一个桶 `08:30~08:59`，导致漏推。
* **防重推原则**：同一个时间桶内**只能触发 1 次** `cron-job.org`（例如 `bucket_minutes=60` 时，不要在 `08:00` 和 `08:30` 各跑一次，否则会发两遍）。

### 4. 以后如何无痛切换触发频率？
例如未来你想把“每 30 分钟一次”改成“每 1 小时一次”，只需做以下 **2 选 1** 的修改（无需改动任何 Python 代码）：
* **方式 A（推荐，直接改 `cron-job.org`）**：
  1. 把 `cron-job.org` 的分钟从 `0, 30` 改为 `0`。
  2. 把 `cron-job.org` 的 Request Body 改成带入参的形式：
     ```json
     {"ref": "main", "inputs": {"bucket_minutes": "60"}}
     ```
* **方式 B（改仓库工作流默认值）**：
  1. 把 `cron-job.org` 的分钟改为 `0`。
  2. 把 `.github/workflows/remind.yml` 中的 `default: "30"` 和 `|| '30'` 改为 `60`。

---

## 四、 加密环境变量（GitHub Secrets）清单

存放在 **`仓库 Settings` → `Secrets and variables` → `Actions` → `Repository secrets`**，严禁明文写入代码或 `reminders.json`。

| Secret 名称 | 是否必填 | 说明与获取方式 |
| :--- | :---: | :--- |
| **`PUSHPLUS_TOKEN`** | ✅ 必填 | 你本人的 PushPlus 主 Token（登录官网首页复制） |
| **`PUSHPLUS_TO_DAD`** | 按需填写 | 爸爸的 32 位好友令牌（PushPlus「好友消息」生成二维码让爸爸微信扫码关注后，在「我的好友」复制） |
| **`PUSHPLUS_TO_MOM`** | 按需填写 | 妈妈的 32 位好友令牌（同上，让妈妈扫码关注后复制） |
| **`SERVERCHAN_KEY`** | 可选 | 方糖气球 `SCT...` 密钥，仅当脚本异常且 PushPlus 本人告警失败时作为备用通道 |

> **提示**：父母扫码成为好友时会自动关注「pushplus 推送加」公众号，建议帮他们将该公众号**置顶**并叮嘱不要取关。

---

## 五、 `reminders.json` 配置字段速查

### 1. 通用字段

| 字段名 | 类型 | 说明 |
| :--- | :---: | :--- |
| **`id`** | String | 提醒唯一标识（英文/数字/下划线），用于日志排查与 `force_id` 单推测试 |
| **`name`** | String | 便于自己识别的备注名称 |
| **`enabled`** | Boolean | 开关：`true` 启用，`false` 暂停（必须小写） |
| **`to_secrets`** | Array | 接收人对应的 Secret 名称列表，如 `["PUSHPLUS_TO_DAD"]`、`["PUSHPLUS_TO_MOM"]` 或两人同时填；留空则推给自己 |
| **`time`** | String | 24 小时制北京时间，推荐 `HH:MM`（脚本已宽容兼容 `8:30`、`08:30`、`8.30`、`8：30`） |
| **`schedule`** | Object | 周期规则对象（见下方 5 种类型） |
| **`title`** | String | 微信推送标题（公开仓库注意脱敏，不写真实姓名与具体处方药名） |
| **`content`** | String | 微信推送正文（支持换行与基础 Markdown） |

### 2. 支持的 5 种 `schedule` 周期写法

* **每日（`daily`）**：`{ "type": "daily" }`
* **每月（`monthly`）**：`{ "type": "monthly", "days": [15, 30], "fallback_month_end": true }`（`-1` 表示当月最后一天；开启 `fallback_month_end` 后，2 月无 30 号自动回退到 28/29 号）
* **每周（`weekly`）**：`{ "type": "weekly", "weekdays": [1, 4] }`（`1`=周一，`7`=周日）
* **固定间隔（`interval`）**：`{ "type": "interval", "start_date": "2026-01-01", "every_days": 14 }`
* **单次定时（`once`）**：`{ "type": "once", "date": "2026-03-10" }`

---

## 六、 `cron-job.org` 定时唤醒配置（仅需建 1 条）

1. 在 GitHub **`Developer settings` → `Fine-grained tokens`** 中，为 `cron-job.org` 使用的 PAT 勾选本仓库的 **`Actions: Read and write`** 权限。
2. 登录 [cron-job.org](https://cron-job.org/) 新建一条计划任务：
   * **URL**：`https://api.github.com/repos/<你的GitHub用户名>/parents_reminder/actions/workflows/remind.yml/dispatches`
   * **Schedule（自定义 / 时区 `Asia/Shanghai`）**：分钟选 `0, 30`，小时选 `7-22`（或按上方对照表调整）
   * **Request Method**：`POST`
   * **Headers**：
     * `Authorization`: `Bearer <你的 GitHub PAT>`
     * `Accept`: `application/vnd.github+json`
     * `Content-Type`: `application/json`
   * **Request Body**：
     ```json
     {"ref": "main", "inputs": {"bucket_minutes": "30"}}
     ```
3. 点击 **`TEST RUN`**，返回 **`204 No Content`** 即配置成功。

---

## 七、 手动测试与本地调试

### 1. GitHub 云端演练
进入仓库 **`Actions`** → **`Parents Auto Reminder`** → **`Run workflow`**：
* **测 2 月月底兜底**：`mock_datetime` 填 `2026-02-28 09:00`，勾选 `dry_run`，确认日志命中 `mom_monthly_dressing`。
* **测 1 小时大桶覆盖**：`bucket_minutes` 填 `60`，`mock_datetime` 填 `2026-03-01 08:00`，勾选 `dry_run`，确认能同时覆盖 `08:00` 与 `08:30` 的提醒。
* **测父母分别真推**：`force_id` 填 `dad_daily_medicine`，不勾选 `dry_run`，确认仅爸爸微信收到推送。

### 2. 本地 PyCharm 调试（可选）
在根目录新建 `local_test.json`（已被 `.gitignore` 忽略）：
```json
{
  "PUSHPLUS_TOKEN": "你的主Token",
  "PUSHPLUS_TO_DAD": "爸爸好友令牌",
  "PUSHPLUS_TO_MOM": "妈妈好友令牌"
}
```
运行命令：
```bash
python remind.py --mock-datetime "2026-02-28 09:00" --bucket-minutes 30 --dry-run
python remind.py --force-id dad_daily_medicine
```