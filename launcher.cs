using System;
using System.Diagnostics;
using System.IO;

// 桌面快捷方式指向这个 exe：
// 图标来自它自己的资源，不依赖 .lnk 的 IconLocation，不会再显示白页。
// 干活的事交给 launch_ui.bat（起服务 + 开窗口），这里只负责把它拉起来。
class WxAssistantLauncher
{
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        string bat = Path.Combine(dir, "launch_ui.bat");
        if (!File.Exists(bat)) return 2;

        var psi = new ProcessStartInfo("cmd.exe", "/c \"" + bat + "\"");
        psi.WorkingDirectory = dir;
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        Process.Start(psi);
        return 0;
    }
}
