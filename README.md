# service.system.wakeupfix

CoreELEC 待机/唤醒链路自动修复插件（服务插件）。把一次 Khadas VIM3 + CoreELEC 21.3 的完整排查结论固化成开机自动执行的修复：

- **挂起失败（假待机）**：WiFi SDIO 设备拒绝休眠（`error -16 EBUSY`），内核挂起失败后盒子停留在屏幕已黑、系统仍在跑的"假待机"状态 → 自动禁用未使用的 WiFi/蓝牙
- **WOL 唤不醒**：bl301 blob 支持 WOL，但内核默认 `Wake-on: d`，PHY 唤醒没开 → 自动 `ethtool -s <iface> wol g`
- **CEC / IR 唤不醒**：`/flash/config.ini` 的唤醒键被注释或格式错误时，bl301 blob 内没有任何唤醒源 → 自动校验并写入 `cec_func_config` / `remotewakeup` / `remotewakeupmask` / `decode_type`
- **配置变更不生效**：config.ini 变更后需要重跑 `inject_bl301` 并重启 → 自动执行，弹窗询问重启

## 排查背景（为什么需要它）

一台长期放置后"TV CEC 唤不醒"的 Khadas VIM3，实测定位出三层问题叠加：

1. **挂起从未真正成功**：`dmesg` 显示 `PM: Device sdio:0001:2 failed to suspend async: error -16`，系统秒退待机，进入 avmute 假待机
2. **bl301 blob 唤醒源为空**：`bl301_manager: IR remote wake-up code: 0xffffffff`。根因是 config.ini 值**必须带单引号**（`remotewakeup='0xff0014eb'`），否则 `inject_bl301` 解析为 `0x00` 或直接跳过
3. **内核 WOL 开关关闭**：`ethtool eth0` 显示 `Wake-on: d`

修复后实测：IR 电源键唤醒、WOL 魔术包唤醒均恢复。IR 唤醒码格式为 NEC 32 位帧 `custom_code(16bit)+键码(8bit)+键码反码(8bit)`，例：`0xff0014eb`（custom `0xff00` + POWER `0x14` + 反码 `0xeb`），可用 `ir-keytable -u` 实测获取。

## 安装

1. 下载 [Releases](https://github.com/caiwx86/service.system.wakeupfix/releases) 中对应版本的 `service.system.wakeupfix-<version>.zip`
2. Kodi → 插件 → 从 zip 安装
3. 重启 Kodi，让服务启动（首次运行会在启动 25 秒后自动应用修复）

也可以从 Kodi 文件源安装：添加 `https://raw.githubusercontent.com/caiwx86/service.system.wakeupfix/gh-pages/` 为文件源。

## 配置（插件设置里逐项可调）

| 设置 | 默认 | 说明 |
|---|---|---|
| 禁用未使用的 WiFi/蓝牙 | 开 | 仅有线用户启用；WiFi 在用请关闭，否则挂起仍会失败 |
| 开启有线网卡 WOL | 开 | 接口名默认 `eth0` |
| 自动维护 config.ini + 重新注入 | 开 | 校验/补全四个唤醒键并重跑 `inject_bl301 -Y` |
| `cec_func_config` | `7f` | CEC 功能位，`0x7f` = 启用全部（含 TV 开机唤醒盒子） |
| `remotewakeup` | 空 | IR 唤醒码，留空则不托管此键 |
| `remotewakeupmask` | `0xffffffff` | 全位匹配 |
| `decode_type` | `0x0` | NEC 协议 |

## 工作原理

- 插件托管键以 `key='value'`（带单引号）写入 `/flash/config.ini`，已有行按正则替换（含被注释的行），缺失行追加
- 写入后自动 `mount -o remount,rw /flash` → 修改 → `inject_bl301 -Y` → remount ro；blob 有变化时弹窗询问是否重启
- CoreELEC 自带的 `update-bl301` 服务每次开机也会重新检查 config.ini 并在 blob 变化时自动重启，本插件与之兼容

## 注意事项

- **libCEC AOCEC 线程崩溃（SIGSEGV）不在此插件范围内**：若 `/storage/.kodi/temp/` 下出现堆栈位于 `CPeripheralCecAdapterUpdateThread` / `CCECStandbyProtection` 的 crashlog，多为定制编译固件自身的 bug，建议换官方 CoreELEC 固件
- 挂起失败还有其它可能来源（USB 设备、DVB 卡等），看 `dmesg | grep "failed to suspend"` 定位

## License

[MIT](LICENSE)
