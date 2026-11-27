"""Configuration schema for mai-panel."""

from maibot_sdk import Field, PluginConfigBase


class PluginInfo(PluginConfigBase):
    config_version: str = Field(default="0.1.0", description="配置版本，由 Runner 管理")


class Config(PluginConfigBase):
    """麦麦生活台基础设置；只负责看板聚合行为，各子插件自身配置仍在对应插件页修改。"""

    plugin: PluginInfo = Field(default_factory=PluginInfo)
    enabled: bool = Field(
        default=True,
        description="关闭后看板暂不拉取子插件运行态数据。",
        json_schema_extra={"label": "启用生活台", "order": 1},
    )
    module_timeout_seconds: float = Field(
        default=2.5,
        ge=0.5,
        le=6.0,
        description="单次聚合探测每个子插件的最长等待秒数，超时自动局部降级。",
        json_schema_extra={"label": "模块超时秒数", "order": 2},
    )
    insights_limit: int = Field(
        default=30,
        ge=5,
        le=100,
        description="看板每次拉取的今日见闻条目上限。",
        json_schema_extra={"label": "见闻条数上限", "order": 3},
    )
    todos_limit: int = Field(
        default=80,
        ge=10,
        le=200,
        description="看板每次拉取的待办条目上限。",
        json_schema_extra={"label": "待办条数上限", "order": 4},
    )
