# 麦麦生活台（mai-panel）

面向 MaiBot 1.4.8+（SDK 2.23.0）的生态聚合 WebUI 插件：将已安装的 **麦的一天（`mai-day`）**、**麦记（`mai-calendar`）**、**麦麦见闻（`mai-insights`）**、**群关系（`mai-circle`）** 与 **麦设（`mai-profile`）** 融合成同一块自适应全景看板，在侧边栏只占用 1 个入口。

![Version](https://img.shields.io/badge/version-0.1.0-brightgreen)
![MaiBot](https://img.shields.io/badge/MaiBot-1.4.8%2B-2f81f7)
![SDK](https://img.shields.io/badge/SDK-2.23.0-0e8a16)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776ab)
![Standalone](https://img.shields.io/badge/独立运行-支持-blue)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

| 项目 | 说明 |
|---|---|
| 当前版本 | `0.1.0` |
| 兼容范围 | MaiBot `1.4.8+` / SDK `2.23.0` |
| 额外依赖 | 无额外第三方依赖 |
| 问题反馈 | [GitHub Issues](https://github.com/ZeyrMe/mai-panel/issues) |

## 核心特性

- **轻量月历、故事编辑与重要日子**：清晰展示公农历、节气与调休状态，支持按当天或全部日期筛选待办；点击日程块可记录并锁定自己的故事经过，或触发后台 AI 异步补写已结束时段；支持在面板直接增删改公历与农历生日/倒计时。
- **群角色与生效范围可视化管理**：自动拉取宿主群名与人物称呼（人工称呼优先），分栏展示每个群在观察采集与各模块中的真实状态；可直接为单群切换生效规则、静音观察群或见闻分享接收群，无需手动抄写群号与标签。
- **可视化作息与信息源设置**：支持在浮层内一键切换生活预设（含学生党、上班族、夜猫子、松弛宅家）、开关每日意图与阶段故事、可视化增删改工作日/周末时间块，以及直接增删改或启停 RSS 订阅源。
- **自适应融入式布局**：自动探测当前已安装的模块，无论安装 1 个还是全部 5 个插件都会自动重排为完整版面，并严格保持各插件独立运行态落盘，不强绑定也不越权修改配置文件。
- **零外部依赖与宿主原生主题适配**：通过 MaiBot `custom_pages` 隔离沙箱运行，直接复用宿主 `--maibot-*` CSS 变量，支持亮暗色与 `mai-moretheme` 多主题切换。

## 检查与测试

```bash
python scripts/check.py
```
