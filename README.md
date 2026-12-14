# 麦麦生活台（mai-panel）

麦麦生活台为 MaiBot 1.4.8（SDK 2.23.0）提供统一的 WebUI 入口，聚合 **麦的一天（`mai-day`）**、**麦记（`mai-calendar`）**、**麦麦见闻（`mai-insights`）**、**群关系（`mai-circle`）**、**麦设（`mai-profile`）** 和 **麦麦深读（`deep-extract`）** 的运行状态。

![Version](https://img.shields.io/badge/version-0.2.0-brightgreen)
![MaiBot](https://img.shields.io/badge/MaiBot-1.4.8%2B-2f81f7)
![SDK](https://img.shields.io/badge/SDK-2.23.0-0e8a16)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776ab)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

| 项目 | 说明 |
|---|---|
| 当前版本 | `0.2.0` |
| 兼容范围 | MaiBot `1.4.8+` / SDK `2.23.0` |
| 额外依赖 | 无额外第三方依赖 |
| 问题反馈 | [GitHub Issues](https://github.com/ZeyrMe/mai-panel/issues) |

## 安装条件

请先在停止运行的 MaiBot 1.4.8 宿主上应用套件中的 `tools/patch_host_linkage.py`，再安装生活台和需要聚合的插件。补丁允许 `zeyr.mai-panel` 调用指定插件的私有 `panel_snapshot` 和 `panel_action`。各插件仍可独立使用，生活台仅通过宿主已登录的 WebUI 操作。

如果已安装的模块显示“未安装或不可见”，请检查插件是否启用、版本是否配套，以及宿主升级后补丁是否仍然生效。模块异常只影响对应数据。人设中的 `private` 值和线索始终隐藏，请在麦设配置页编辑。

## 核心特性

- **运行状态**：顶部显示上次刷新时间和异常数。“模块”内可查看深读熔断来源、恢复倒计时与待发数，见闻分享、总结失败和待结算计数，以及作息、见闻、群关系的频率异常明细。
- **重复待办与日历导出**：新增待办时可按日、周或月生成 2 至 12 条独立记录，次数含首次。档期预览仅检查首次。点击“导出 iCal”可导出有起止时间且已确认、尚未结束的日程，排除日常关心。宿主限制下载时可全选复制并保存为 UTF-8 的 `.ics` 文件。
- **编辑与键盘操作**：轮询或校验提示出现时保留未提交的内容和光标。`Tab` 与 `Shift + Tab` 在弹窗中移动焦点，`Esc` 关闭并返回原入口。
- **轻量月历、故事编辑与重要日子**：清晰展示公农历、节气与调休状态，支持按当天或全部日期筛选待办；点击日程块可记录并锁定自己的故事经过，或触发后台 AI 异步补写已结束时段；支持在面板直接增删改公历与农历生日/倒计时。
- **群角色与生效范围可视化管理**：自动拉取宿主群名与人物称呼（人工称呼优先），分栏展示每个群在观察采集与各模块中的真实状态；可直接为单群切换生效规则、静音观察群或见闻分享接收群，无需手动抄写群号与标签。
- **可视化作息与信息源设置**：支持在浮层内一键切换生活预设（含学生党、上班族、夜猫子、松弛宅家）、开关每日意图与阶段故事、可视化增删改工作日/周末时间块，以及直接增删改或启停 RSS 订阅源。
- **按需显示**：按可用模块排列卡片，深读只提供状态。修改通过对应插件的管理接口保存。
- **零外部依赖与宿主原生主题适配**：通过 MaiBot `custom_pages` 隔离沙箱运行，直接复用宿主 `--maibot-*` CSS 变量，支持亮暗色与 `mai-moretheme` 多主题切换。

## 检查与测试

```bash
python scripts/check.py
```

在装有 Node.js 和 `jsdom` 26.1.0 的开发环境中，可运行 `node --test tests/test_webui_dom.cjs`，验证后台刷新、弹窗输入和焦点、导出、作息字段以及异常状态。插件运行时无需 Node.js。
