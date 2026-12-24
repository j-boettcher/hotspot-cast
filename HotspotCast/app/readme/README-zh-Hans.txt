HotspotCast
===========

将 Mac 的声音实时传输到 HomePod、HomePod 立体声对或其他隔空播放（AirPlay）扬声器。当 macOS 自带的隔空播放无法使用时很有帮助，例如扬声器是通过 Mac 的互联网共享连接的。

需要 macOS 14.4 或更高版本。“AppleSilicon”适用于配备 M 芯片的 Mac，“Intel”适用于较旧的 Mac（请查看苹果菜单 > 关于本机）。


安装

1. 将 HotspotCast 拖到“应用程序”文件夹，然后打开。
2. macOS 会提示无法验证此 App，因为它未经 Apple 公证。请仅在信任来源时打开：系统设置 > 隐私与安全 > 最下方的“仍要打开”。
3. 屏幕右上角的菜单栏中会出现一个扬声器图标。


使用

1. 点按图标并打开开关。macOS 会询问是否允许访问本地网络和录制系统音频，请全部允许。不会存储任何内容。
2. 如果有多个扬声器，请在“输出”中选择一个。
3. 请保持将 Mac 自带的扬声器选为声音输出。HotspotCast 传输期间，Mac 本身会静音。


须知

- 声音大约延迟 1 秒：适合听音乐，不适合看视频。
- 声音中断或有杂音：延迟 > “稳定”。此时声音延迟将近 2 秒。
- 播放期间，Mac 的音量键控制扬声器的音量。结束后，Mac 会恢复自己的音量。
- “排除 App”：勾选的 App 和系统声音在 Mac 上播放，而不是在扬声器上播放。
- 静音 5 分钟后，HotspotCast 会释放扬声器。声音持续超过 1 秒时会继续传输。
- HotspotCast 每天向 GitHub 查询一次是否有新版本，并在菜单中显示。不会自动安装任何内容。可通过“检查新版本”关闭此功能。
- 如果左右声道相反：输出 > “交换左右声道”。
- 需要配对或密码的设备不会显示。
- 已使用 HomePod 2 立体声对和配备 M1 的 iMac 测试。Intel 版本已构建，但尚未测试。
- 遇到问题时可查看日志：菜单中的“显示日志” (~/Library/Logs/HotspotCast/hotspotcast.log)
- 源代码、新版本和问题反馈：https://github.com/j-boettcher/hotspot-cast

HotspotCast 是采用 MIT 许可证的自由软件（见 LICENSE）。其中包含 Python、pyatv 和其他自由软件库，它们的许可证位于 App 内的 Contents/Resources/python/lib/python3.12。
