# -*- coding: utf-8 -*-
"""渠道适配器集合：仅保留企业微信客服（python 备用，与 node 套互斥避让）。"""
from .wecom_kf import WeComKfChannel

CHANNEL_CLASSES = {
    "wecom_kf": WeComKfChannel,
}


def build_channels(cfg_channels, logger=None):
    """按配置实例化全部渠道适配器（不论 enabled，状态页要显示停用项）。"""
    out = []
    for name, cls in CHANNEL_CLASSES.items():
        ch = cls((cfg_channels or {}).get(name) or {})
        if logger:
            ch.set_logger(logger)
        out.append(ch)
    return out
