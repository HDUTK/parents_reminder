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