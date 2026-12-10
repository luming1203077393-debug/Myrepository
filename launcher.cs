using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Threading;

class WxAssistantLauncher
{
    const int Port = 8765;
    static readonly string Dir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
    static string _log;

    static void Log(string s)
    {
        try
        {
            if (_log == null)
            {
                Directory.CreateDirectory(Path.Combine(Dir, "logs"));
                _log = Path.Combine(Dir, @"logs\launcher.log");
            }
            File.AppendAllText(_log, DateTime.Now.ToString("HH:mm:ss.fff") + "  " + s + "\r\n");
        }
        catch { }
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
    static extern IntPtr ShellExecuteW(IntPtr hwnd, string op, string file, string prm, string dir, int show);

    static bool PortOpen()
    {
        try
        {
            using (var c = new TcpClient())
            {
                IAsyncResult ar = c.BeginConnect("127.0.0.1", Port, null, null);
                if (!ar.AsyncWaitHandle.WaitOne(250)) return false;
                c.EndConnect(ar);
                return true;
            }
        }
        catch { return false; }
    }

    static int Main(string[] args)
    {
        bool noBrowser = false;
        foreach (var a in args)
            if (a.Equals("--no-browser", StringComparison.OrdinalIgnoreCase)) noBrowser = true;

        Log("=== start, Dir=" + Dir + " noBrowser=" + noBrowser);

        if (!PortOpen())
        {
            string pyw = Path.Combine(Dir, @"venv\Scripts\pythonw.exe");
            string srv = Path.Combine(Dir, "server.py");
            Log("pyw exists=" + File.Exists(pyw) + " srv exists=" + File.Exists(srv));
            if (!File.Exists(pyw) || !File.Exists(srv)) { Log("missing files, exit 2"); return 2; }
            try
            {
                var psi = new ProcessStartInfo(pyw, "\"" + srv + "\"");
                psi.WorkingDirectory = Dir;
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                var p = Process.Start(psi);
                Log("pythonw started pid=" + (p == null ? "null" : p.Id.ToString()));
            }
            catch (Exception ex) { Log("pythonw FAILED " + ex.Message); }

            for (int i = 0; i < 40 && !PortOpen(); i++) Thread.Sleep(300);
            Log("port after wait=" + PortOpen());
        }
        else Log("port already open");

        if (noBrowser) { Log("skip browser"); return 0; }

        string url = "http://127.0.0.1:" + Port;
        string edge = @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe";
        if (!File.Exists(edge)) edge = @"C:\Program Files\Microsoft\Edge\Application\msedge.exe";
        Log("edge exists=" + File.Exists(edge));

        if (File.Exists(edge))
        {
            IntPtr r = ShellExecuteW(IntPtr.Zero, "open", edge,
                "--app=" + url + " --window-size=1420,980", Dir, 1);
            Log("ShellExecuteW edge -> " + r.ToInt64());
            if (r.ToInt64() > 32) return 0;
        }

        IntPtr r2 = ShellExecuteW(IntPtr.Zero, "open", url, null, Dir, 1);
        Log("ShellExecuteW url -> " + r2.ToInt64());
        return 0;
    }
}
