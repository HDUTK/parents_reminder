# 父母微信定时提醒系统（parents_reminder）

基于 **GitHub Actions (Public 公开库 0 额度消耗) + Python + cron-job.org + PushPlus 好友消息** 构建的轻量级云端定时提醒系统。

无需本地电脑开机、无需父母注册账号、无需建群，通过 PushPlus「好友消息」将吃药、换药、复查等周期性提醒精准分别推送到父亲与母亲各自的个人微信；所有提醒规则集中在 `reminders.json` 中维护，日后修改时间、增删提醒或临时暂停，只需在线编辑 JSON 文件即可自动生效。

---

## 一、 系统核心运行原理

```text
[1. 定时唤醒] cron-job.org (每天 07:00~22:30 每 30 分钟触发一次)
       │  发送 POST 请求调用 GitHub workflow_dispatch API
       ▼
[2. 环境装载] GitHub Actions (ubuntu-slim 公开库免费额度，单次约 10 秒)
       │  拉取代码并一次性注入 ALL_SECRETS 加密环境变量
       ▼
[3. 规则匹配] remind.py 按北京时间 (UTC+8) 划定 30 分钟时间桶
       ├──▶ 匹配日期规则：daily / monthly(含2月月底兜底) / weekly / interval / once
       ├──▶ 匹配时间桶：[H:00~H:29] 或 [H:30~H:59]（容忍云端排队延迟，不漏不重）
       └──▶ 当前时段无到期提醒 ──▶ 静默退出（零打扰）
       ▼
[4. 分别推送] 按接收人分组（同一人同时段多条提醒自动合并为一条）
       ├──▶ 调用 PushPlus 好友消息 (to=PUSHPLUS_TO_DAD) ──▶ 私发爸爸微信
       ├──▶ 调用 PushPlus 好友消息 (to=PUSHPLUS_TO_MOM) ──▶ 私发妈妈微信
       └──▶ 发生配置或网络异常 ──▶ 仅告警通知本人（支持 Server酱 备用兜底）