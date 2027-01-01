# -*- coding: utf-8 -*-
# service.system.wakeupfix - CoreELEC 待机/唤醒链路自动修复
#
# 修复内容（对应 2027-01 Khadas VIM3 + CoreELEC 21.3 排查结论）：
#   1. WiFi/BT SDIO 设备拒绝休眠 -> 内核挂起失败 (error -16 EBUSY)，
#      盒子进入"假待机"（屏幕黑、系统还在跑），CEC 唤醒表现异常。
#      -> 禁用未使用的 WiFi 技术 + 杀掉 hciattach。
#   2. 内核侧 WOL 默认关闭 (Wake-on: d)，即使 bl301 blob 支持 WOL，
#      PHY 唤醒也不会被打开。 -> ethtool -s <iface> wol g。
#   3. /flash/config.ini 的 cec_func_config / remotewakeup /
#      remotewakeupmask / decode_type 必须带单引号且值正确，否则
#      inject_bl301 解析为 0（remotewakeup=0x00）或根本不解析，
#      blob 内唤醒源为空 -> TV CEC / IR / WOL 均唤不醒。
#      -> 自动校验、补全并重新注入。
#
# 实现注意：
#   - 服务以 start="startup" 运行，与 Kodi 插件扫描并发。xbmcaddon.Addon()
#     必须在扫描完成后再创建，否则设置定义未加载，getSettingBool 等
#     类型化访问器会抛 TypeError: Invalid setting type。
#   - 兜底：类型化访问器失败时回退到字符串访问器（布尔值为 "true"/"false"）。
#
# 注：libCEC AOCEC 线程崩溃（SIGSEGV）属于定制系统自身 bug，
#     请换官方 CoreELEC 固件解决，本插件不处理。

import os
import re
import subprocess
import time

import xbmc
import xbmcaddon
import xbmcgui

ADDON_ID = "service.system.wakeupfix"
TAG = "[%s] " % ADDON_ID
ADDON = None

# 本插件托管的 config.ini 键（含引号写入）
CONFIG_KEYS = [
    ("cec_func_config", "cec_func_config"),
    ("remotewakeup", "remotewakeup"),
    ("remotewakeupmask", "remotewakeupmask"),
    ("decode_type", "decode_type"),
]


def log(msg, level=xbmc.LOGINFO):
    xbmc.log(TAG + str(msg), level)


def run(cmd, timeout=180):
    log("run: %s" % cmd)
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        out = ((p.stdout or "") + (p.stderr or "")).strip()
        if out:
            log("  -> %s" % out[-400:])
        return p.returncode, out
    except Exception as e:  # noqa: BLE001
        log("  !! exception: %s" % e, xbmc.LOGERROR)
        return 1, str(e)


def get_setting_bool(setting_id, default=True):
    """类型化访问器 + 字符串兜底，避免设置定义未就绪时崩溃。"""
    try:
        return ADDON.getSettingBool(setting_id)
    except Exception:  # noqa: BLE001
        raw = ADDON.getSetting(setting_id)
        if raw in ("true", "false", ""):
            if raw == "":
                return default
            return raw == "true"
        return default


def get_setting_str(setting_id):
    return (ADDON.getSetting(setting_id) or "").strip()


def fix_wifi_bt():
    """禁用未使用的 WiFi/蓝牙，解除挂起 EBUSY。"""
    if not get_setting_bool("fix_wifi"):
        return
    rc, _ = run("connmanctl disable wifi")
    run("killall hciattach 2>/dev/null")
    if rc == 0:
        log("WiFi/BT 已禁用（挂起 EBUSY 修复）")
    else:
        log("connmanctl disable wifi 失败 rc=%s" % rc, xbmc.LOGWARNING)


def fix_wol():
    """打开内核网卡 WOL 开关。"""
    if not get_setting_bool("enable_wol"):
        return
    iface = get_setting_str("wol_iface") or "eth0"
    run("ethtool -s %s wol g" % iface)
    _, out = run("ethtool %s 2>/dev/null | grep Wake-on" % iface)
    log("WOL 状态: %s" % out.replace("\n", " / "))


def fix_config_ini():
    """校验/补全 config.ini 唤醒键；有变更则重跑 inject_bl301。

    返回 (changed, blob_updated)
    """
    if not get_setting_bool("apply_config"):
        return False, False
    path = "/flash/config.ini"
    if not os.path.exists(path):
        log("未找到 /flash/config.ini，跳过", xbmc.LOGWARNING)
        return False, False

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()

    changed = False
    for setting_id, key in CONFIG_KEYS:
        val = get_setting_str(setting_id)
        if not val:
            # 留空的键不托管（例如未配置 IR 唤醒码时不动 remotewakeup）
            continue
        want = "%s='%s'" % (key, val)
        pat = re.compile(r"^\s*#?\s*%s\s*=.*$" % re.escape(key))
        found = False
        for i, line in enumerate(lines):
            if pat.match(line):
                found = True
                if line.strip() != want:
                    log("config.ini: %r -> %s" % (line.strip(), want))
                    lines[i] = want
                    changed = True
                break
        if not found:
            log("config.ini: append %s" % want)
            lines.append(want)
            changed = True

    if not changed:
        log("config.ini 已符合预期，无需变更")
        return False, False

    run("mount -o remount,rw /flash")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    run("sync")

    # 重新注入 blob（-Y 自动确认）
    _, out = run("inject_bl301 -Y")
    blob_updated = "Update of BL301.bin on eMMC is not needed" not in out
    log("inject_bl301 完成, blob_updated=%s" % blob_updated)

    run("mount -o remount,ro /flash 2>/dev/null")

    if blob_updated:
        try:
            dialog = xbmcgui.Dialog()
            do_reboot = dialog.yesno(
                "WakeUp Fix",
                "唤醒配置已写入 bl301 blob，需要重启后生效。\n现在重启吗？",
            )
            if do_reboot:
                log("用户确认重启")
                run("sync && reboot")
            else:
                log("用户选择稍后重启（下次开机 update-bl301 也会自动应用）")
        except Exception as e:  # noqa: BLE001
            log("弹窗失败: %s" % e, xbmc.LOGWARNING)
    return changed, blob_updated


def main():
    global ADDON
    # 等 Kodi 完成插件扫描后再创建 Addon 对象，否则设置定义未加载
    time.sleep(25)
    ADDON = xbmcaddon.Addon()
    log("启动：开始应用唤醒链路修复（raw fix_wifi=%r）" % ADDON.getSetting("fix_wifi"))
    fix_wifi_bt()
    fix_wol()
    try:
        fix_config_ini()
    except Exception as e:  # noqa: BLE001
        log("config.ini 处理异常: %s" % e, xbmc.LOGERROR)
    log("完成")


if __name__ == "__main__":
    main()
