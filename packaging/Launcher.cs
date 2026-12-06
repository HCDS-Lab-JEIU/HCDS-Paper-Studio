using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;

class Launcher {
    const string Name = "HCDS Paper Studio";

    static string Interpreter(string root) {
        string path = Environment.GetEnvironmentVariable("HCDS_PYTHON");
        string local = Path.Combine(root, "python.local.txt");
        if (String.IsNullOrWhiteSpace(path) && File.Exists(local))
            path = File.ReadAllText(local, Encoding.UTF8).Trim();
        if (!String.IsNullOrWhiteSpace(path)) {
            if (!Path.IsPathRooted(path) || !File.Exists(path))
                throw new FileNotFoundException("HCDS_PYTHON 또는 python.local.txt에 지정한 python.exe의 절대 경로를 확인하세요.");
            return path;
        }
        foreach (string entry in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';')) {
            string dir = entry.Trim().Trim('"');
            if (!Path.IsPathRooted(dir)) continue;
            string exe = Path.Combine(dir, "python.exe");
            if (File.Exists(exe)) return exe;
        }
        throw new FileNotFoundException("Python을 찾지 못했습니다. HCDS_PYTHON에 python.exe의 절대 경로를 설정하세요.");
    }

    [STAThread]
    static int Main(string[] args) {
        bool check = args.Length == 1 && args[0] == "--check";
        try {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            var start = new ProcessStartInfo {
                FileName = Interpreter(root),
                WorkingDirectory = root,
                Arguments = "-X utf8 app.py",
                CreateNoWindow = true,
                UseShellExecute = false,
                RedirectStandardError = true,
                StandardErrorEncoding = Encoding.UTF8
            };
            if (check) start.Arguments += " --check";
            else if (args.Length == 1) {
                string folder = Path.GetFullPath(args[0]).TrimEnd('\\') + @"\.";
                start.Arguments += " \"" + folder + "\"";
            }
            using (var proc = Process.Start(start)) {
                var tail = new StringBuilder();
                string line;
                while ((line = proc.StandardError.ReadLine()) != null) {
                    tail.AppendLine(line);
                    if (tail.Length > 2000) tail.Remove(0,tail.Length-2000);
                }
                proc.WaitForExit();
                if (proc.ExitCode != 0 && !check)
                    MessageBox.Show("실행 오류 " + proc.ExitCode + "\n" + tail, Name);
                return proc.ExitCode;
            }
        } catch (Exception ex) {
            if (!check) MessageBox.Show(ex.Message, Name);
            return 1;
        }
    }
}
