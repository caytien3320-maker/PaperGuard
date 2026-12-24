using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("PaperGuard Setup")]
[assembly: AssemblyDescription("PaperGuard 私有运行环境安装器")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace PaperGuardSetup {
    public sealed class Package {
        public string name { get; set; }
        public string version { get; set; }
        public string url { get; set; }
        public string filename { get; set; }
        public string sha256 { get; set; }
        public long size { get; set; }
    }

    sealed class SetupFailure : Exception {
        internal SetupFailure(string text) : base(text) { }
    }

    sealed class Installer {
        const long PackageLimit = 64L * 1024 * 1024;
        const long ExpandedLimit = 384L * 1024 * 1024;
        static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
        static readonly StringComparer PathOrder = StringComparer.OrdinalIgnoreCase;
        static readonly Regex Device = new Regex(@"^(CON|AUX|PRN|NUL|COM[1-9]|LPT[1-9])(\.|$)",
                                                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        readonly List<string> files = new List<string>();
        readonly HashSet<string> folders = new HashSet<string>(PathOrder);
        readonly HashSet<string> seen = new HashSet<string>(PathOrder);
        readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 8 * 1024 * 1024 };
        readonly Package[] packages;
        readonly string parent;
        readonly string destination;
        readonly string stage;
        readonly string cache;
        readonly string python;
        long expanded;
        public readonly bool Desktop;
        public int Count { get { return packages.Length; } }
        public string Version { get { return packages[0].version; } }

        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true, EntryPoint="CreateDirectoryW")]
        static extern bool NewFolder(string path, IntPtr security);

        static void Need(bool ok, string message) {
            if (!ok) throw new SetupFailure(message);
        }

        static bool Exists(string path) {
            try { File.GetAttributes(path); return true; }
            catch (FileNotFoundException) { return false; }
            catch (DirectoryNotFoundException) { return false; }
        }

        // Reject redirections before following directory names supplied by the filesystem.
        static void Local(string path) {
            string root = Path.GetPathRoot(path);
            Need(Regex.IsMatch(root, @"^[A-Za-z]:\\$") && path.IndexOf(':', 2) < 0, "请使用本机普通目录。");
            DriveType type = new DriveInfo(root).DriveType;
            Need(type == DriveType.Fixed || type == DriveType.Removable || type == DriveType.Ram,
                 "不支持网络磁盘或未知磁盘。");
            string item = root;
            foreach (string name in path.Substring(root.Length).Split('\\')) {
                if (name.Length == 0) continue;
                item = Path.Combine(item, name);
                if (!Exists(item)) break;
                Need((File.GetAttributes(item) & FileAttributes.ReparsePoint) == 0, "目录或文件包含链接，已停止。");
            }
        }

        static void Component(string s) {
            Need(!String.IsNullOrEmpty(s) && s != "." && s != ".." && s.TrimEnd(' ', '.') == s &&
                 s.IndexOfAny(Path.GetInvalidFileNameChars()) < 0 && !Device.IsMatch(s),
                 "压缩包内含异常路径。");
        }

        public Installer(string cacheDirectory) {
            string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            Local(root);
            string desktopFile = Path.Combine(root, "PaperGuard.exe");
            string engine = Path.Combine(root, @"skills\paper-guard\scripts\engine");
            Desktop = File.Exists(desktopFile);
            parent = Desktop ? root : engine;
            Local(parent);
            string entry = Desktop ? desktopFile : Path.Combine(engine, "console.py");
            Need(File.Exists(entry), "请先解压完整的桌面包或 Skills 包，再从包根目录启动 Setup.exe。");
            Local(entry);
            destination = Path.Combine(parent, "runtime");
            Need(!Exists(destination), "runtime 已存在。为保护已有文件，安装已停止。请核对版本或改用新解压的完整包。");
            stage = Path.Combine(parent, "g" + Guid.NewGuid().ToString("N").Substring(0, 8));
            if (cacheDirectory != null) {
                Need(!String.IsNullOrWhiteSpace(cacheDirectory), "需要指定本机缓存目录。");
                cache = Path.GetFullPath(cacheDirectory);
                Local(cache);
                Need(Directory.Exists(cache), "缺少本机缓存目录。");
            }
            using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("runtime-lock.json")) {
                Need(resource != null, "缺少内置版本清单。");
                using (var reader = new StreamReader(resource, Utf8, true))
                    packages = json.Deserialize<Package[]>(reader.ReadToEnd());
            }
            Need(packages != null && packages.Length == 15 && packages[0].name == "python",
                 "运行环境清单不完整。");
            Match version = Regex.Match(Version, @"^3\.(\d{2})\.\d+$");
            Need(version.Success, "Python 版本无法识别。");
            string abi = "3" + version.Groups[1].Value;
            python = "python" + abi;
            var unique = new HashSet<string>(PathOrder);
            foreach (Package p in packages) {
                Component(p.filename);
                Need(unique.Add(p.filename) && Regex.IsMatch(p.sha256, @"^[a-fA-F0-9]{64}$") &&
                     p.size >= 0 && p.size <= PackageLimit, "依赖锁文件不合法。");
                var uri = new Uri(p.url, UriKind.Absolute);
                bool first = p == packages[0];
                string host = first ? "www.python.org" : "files.pythonhosted.org";
                Need(uri.Scheme == "https" && uri.Host == host && uri.Port == 443 &&
                     uri.UserInfo == "" && uri.Query == "" && uri.Fragment == "" &&
                     p.url == "https://" + host + uri.AbsolutePath &&
                     uri.AbsolutePath.EndsWith("/" + p.filename, StringComparison.Ordinal),
                     "依赖来源不在允许范围内。");
                if (first) {
                    Need(p.filename == "python-" + Version + "-embed-amd64.zip" &&
                         uri.AbsolutePath == "/ftp/python/" + Version + "/" + p.filename,
                         "需要官方 Windows x64 嵌入式 Python。");
                } else {
                    Need(uri.AbsolutePath.StartsWith("/packages/", StringComparison.Ordinal) &&
                         Regex.IsMatch(p.filename, @"-(?:py3-none-(?:any|win_amd64)|cp" + abi + "-cp" + abi +
                                       @"-win_amd64|cp3\d{1,2}-abi3-win_amd64)\.whl$"),
                         "依赖与 Python 版本不匹配。请检查锁文件。");
                    Match stable = Regex.Match(p.filename, @"-cp(\d+)-abi3-");
                    Need(!stable.Success || Int32.Parse(stable.Groups[1].Value) <= Int32.Parse(abi),
                         "依赖的稳定 ABI 版本过高。");
                }
            }
        }

        static string Hash(Stream input) {
            using (var h = SHA256.Create())
                return BitConverter.ToString(h.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
        }

        static long Copy(Stream input, Stream output, long limit, CancellationToken cancel) {
            byte[] buffer = new byte[65536];
            int n;
            long total = 0;
            while ((n = input.Read(buffer, 0, buffer.Length)) != 0) {
                cancel.ThrowIfCancellationRequested();
                total += n;
                Need(total <= limit, "文件长度超过安全上限。");
                output.Write(buffer, 0, n);
            }
            return total;
        }

        void Acquire(Package package, MemoryStream target, CancellationToken cancel) {
            long max = package.size == 0 ? PackageLimit : package.size;
            if (cache != null) {
                string path = Path.Combine(cache, package.filename);
                Local(path);
                Need(File.Exists(path), "本地缓存缺少 " + package.filename);
                using (var f = File.OpenRead(path)) Copy(f, target, max, cancel);
            } else {
                var request = (HttpWebRequest)WebRequest.Create(package.url);
                request.Method = "GET";
                request.Proxy = null;
                request.Credentials = null;
                request.UseDefaultCredentials = false;
                request.AllowAutoRedirect = false;
                request.AutomaticDecompression = DecompressionMethods.None;
                request.Timeout = 30000;
                request.ReadWriteTimeout = 20000;
                request.UserAgent = "PaperGuard-Setup/1";
                request.CachePolicy = new System.Net.Cache.RequestCachePolicy(
                    System.Net.Cache.RequestCacheLevel.NoCacheNoStore);
                using (cancel.Register(request.Abort))
                using (var response = (HttpWebResponse)request.GetResponse()) {
                    Need(response.StatusCode == HttpStatusCode.OK && response.ResponseUri.AbsoluteUri == package.url,
                         "已拒绝重定向或非正常响应。");
                    Need(response.ContentLength <= max, "远端文件长度不符合清单。");
                    using (Stream stream = response.GetResponseStream()) Copy(stream, target, max, cancel);
                }
            }
            target.Position = 0;
            Need((package.size == 0 || target.Length == package.size) &&
                 String.Equals(Hash(target), package.sha256, StringComparison.OrdinalIgnoreCase),
                 "SHA-256 或长度校验失败，已停止。项目为 " + package.name);
            target.Position = 0;
        }

        void EnsureFolder(string path) {
            if (PathOrder.Equals(stage, path) || folders.Contains(path)) return;
            Need(path.StartsWith(stage + "\\", StringComparison.OrdinalIgnoreCase), "解压目录越界。");
            EnsureFolder(Path.GetDirectoryName(path));
            Need(NewFolder(path, IntPtr.Zero), "无法安全创建子目录。请解压至较短且可写的本地路径。");
            folders.Add(path);
        }

        FileStream NewFile(string path) {
            Need(path.StartsWith(stage + "\\", StringComparison.OrdinalIgnoreCase), "解压路径越界。");
            Need(path.Length < 258, "文件路径过长。请将完整程序包移动至较短的本地路径。");
            EnsureFolder(Path.GetDirectoryName(path));
            Local(path);
            var output = File.Open(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            files.Add(path);
            return output;
        }

        void Expand(Stream source, bool embed, CancellationToken cancel) {
            using (var zip = new ZipArchive(source, ZipArchiveMode.Read, true)) {
                Need(zip.Entries.Count > 0 && zip.Entries.Count <= 10000, "压缩包条目数异常。");
                foreach (var entry in zip.Entries) {
                    cancel.ThrowIfCancellationRequested();
                    int kind = (entry.ExternalAttributes >> 16) & 0xf000;
                    Need((kind == 0 || kind == 0x8000 || kind == 0x4000) &&
                         (entry.ExternalAttributes & 0x400) == 0, "压缩包中出现链接或特殊对象。");
                    string name = entry.FullName;
                    Need(!String.IsNullOrEmpty(name) && name.IndexOf('\\') < 0 && !name.StartsWith("/"),
                         "压缩包中包含不安全的路径。");
                    string[] parts = name.TrimEnd('/').Split('/');
                    foreach (string part in parts) Component(part);
                    if (name.EndsWith("/")) continue;
                    if (embed && PathOrder.Equals(name, python + "._pth")) continue;
                    if (!embed) {
                        if (parts.Length >= 3 && parts[0].EndsWith(".data", StringComparison.OrdinalIgnoreCase)
                            && (parts[1] == "purelib" || parts[1] == "platlib")) {
                            name = String.Join("/", parts, 2, parts.Length - 2);
                        }
                        name = "Lib/site-packages/" + name;
                    }
                    string path = Path.GetFullPath(Path.Combine(stage, name.Replace('/', '\\')));
                    Need(seen.Add(path) && seen.Count <= 20000, "压缩包存在重名文件或条目过多。");
                    Need(entry.Length >= 0 && entry.Length <= PackageLimit &&
                         (expanded += entry.Length) <= ExpandedLimit, "展开体积超过限制。");
                    using (var stream = entry.Open())
                    using (var output = NewFile(path))
                        Need(Copy(stream, output, entry.Length, cancel) == entry.Length, "压缩文件不完整。");
                }
            }
        }

        void Save(string file, string value) {
            using (Stream stream = NewFile(Path.Combine(stage, file)))
            using (var writer = new StreamWriter(stream, Utf8)) writer.Write(value);
        }

        void VerifyTree() {
            // 不跟随新出现的文件夹或链接。只核对本次自己创建的目录。
            var remaining = new HashSet<string>(files, PathOrder);
            foreach (string dir in folders.Concat(new [] {stage})) {
                Local(dir);
                foreach (string child in Directory.EnumerateFileSystemEntries(dir)) {
                    var attr = File.GetAttributes(child);
                    Need((attr & FileAttributes.ReparsePoint) == 0 &&
                         ((attr & FileAttributes.Directory) != 0 ? folders.Contains(child) : remaining.Remove(child)),
                         "临时目录中出现未登记的内容，未启用。");
                }
            }
            Need(remaining.Count == 0, "临时目录文件不完整，未启用。");
        }

        void CleanUp() {
            // 仅回收本轮 CreateNew 创建的文件和本轮建立的空目录，不做递归删除。
            foreach (string path in files) {
                try { Local(path); File.Delete(path); } catch { }
            }
            foreach (string dir in folders.OrderByDescending(x => x.Length).Concat(new [] {stage})) {
                try { Local(dir); Directory.Delete(dir, false); } catch { }
            }
        }

        public void Install(Action<int,string> report, CancellationToken cancel) {
            if (cache == null) ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            Local(parent);
            Need(!Exists(destination) && NewFolder(stage, IntPtr.Zero), "目标已存在或目录不可写，未覆盖原有文件。");
            bool committed = false;
            try {
                for (int i = 0; i < Count; i++) {
                    var p = packages[i];
                    cancel.ThrowIfCancellationRequested();
                    report(i, (cache == null ? "下载并核验  " : "读取并核验  ") + p.name + "  " + p.version);
                    using (var bytes = new MemoryStream()) {
                        Acquire(p, bytes, cancel);
                        Expand(bytes, i == 0, cancel);
                    }
                }
                report(Count, "正在核对本地文件并生成完整性清单");
                Need(File.Exists(Path.Combine(stage, "python.exe")) && File.Exists(Path.Combine(stage, python + ".zip"))
                     && File.Exists(Path.Combine(stage, python + ".dll")), "Python 组件不完整。");
                Save(python + "._pth", python + ".zip\r\n.\r\nLib/site-packages\r\n");
                var records = new List<object>();
                foreach (string file in files.OrderBy(f => f, PathOrder)) {
                    cancel.ThrowIfCancellationRequested();
                    Local(file);
                    using (var f = File.OpenRead(file)) records.Add(new {
                        path = file.Substring(stage.Length + 1).Replace('\\','/'), sha256 = Hash(f)
                    });
                }
                Save("installed.json", json.Serialize(new {files = records}));
                VerifyTree();
                cancel.ThrowIfCancellationRequested();
                Local(stage);
                Need(!Exists(destination), "目录已存在，未覆盖。");
                Directory.Move(stage, destination);
                committed = true;
            } finally {
                if (!committed) CleanUp();
            }
        }
    }

    sealed class SetupForm : Form {
        readonly Installer setup;
        readonly Color green = Color.FromArgb(23, 85, 70);
        readonly Color ink = Color.FromArgb(32, 51, 44);
        readonly Label status;
        readonly Button install;
        readonly Button cancel;
        readonly ProgressBar progress;
        readonly CheckBox consent;
        readonly CancellationTokenSource stop = new CancellationTokenSource();
        bool running;
        public bool Success { get; private set; }

        Label Line(string text, int top, int height, float size, bool bold, Color color) {
            var label = new Label {
                Text = text, Location = new Point(32, top), Size = new Size(588, height),
                ForeColor = color, UseMnemonic = false, TextAlign = ContentAlignment.MiddleLeft,
                Font = new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular)
            };
            Controls.Add(label);
            return label;
        }

        Button ActionButton(string caption, int left, int width, Color back, Color fore) {
            var b = new Button {
                Text = caption, Left = left, Top = 377, Width = width, Height = 42,
                FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand,
                BackColor = back, ForeColor = fore,
                Font = new Font("Microsoft YaHei UI", 10, FontStyle.Bold)
            };
            b.FlatAppearance.BorderSize = 0;
            Controls.Add(b);
            return b;
        }

        public SetupForm(Installer engine) {
            setup = engine;
            Text = "PaperGuard   ·   安装本地运行环境";
            Font = new Font("Microsoft YaHei UI", 10);
            BackColor = Color.FromArgb(248, 250, 247);
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(652, 444);
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            ShowIcon = false;
            StartPosition = FormStartPosition.CenterScreen;
            Line("PaperGuard     /     " + (setup.Desktop ? "Windows 桌面版" : "Codex Skills 版"),
                 21, 30, 11, true, green);
            Line("安装本地运行环境", 56, 48, 21, true, ink);
            Line("仅安装 Python " + setup.Version + " 和 " + (setup.Count - 1) +
                 " 个依赖包。不会读取或上传论文。", 109, 32, 10.5f, false, ink);
            Line("下载来源    www.python.org   ·   files.pythonhosted.org", 157, 28, 10, true, green);
            Line("网站可见 IP 和软件包请求。安装器将逐项核对 SHA-256，\r\n" +
                 "只写入本软件的私有目录，不修改系统 Python 或执行策略。", 187, 53, 10, false, ink);
            consent = new CheckBox {
                Text = "我同意从上述站点下载并安装这些软件依赖。", Left = 35, Top = 252,
                Width = 570, Height = 35, ForeColor = ink, Cursor = Cursors.Hand
            };
            Controls.Add(consent);
            progress = new ProgressBar { Maximum = setup.Count + 1, Left = 35, Top = 304, Width = 582, Height = 9 };
            Controls.Add(progress);
            status = Line("尚未联网。确认后开始安装。", 320, 48, 9.5f, false, green);
            cancel = ActionButton("取消", 353, 97, Color.FromArgb(230, 237, 230), ink);
            install = ActionButton("下载并安装", 463, 154, green, Color.White);
            install.Enabled = false;
            consent.CheckedChanged += delegate { install.Enabled = consent.Checked && !running; };
            install.Click += Start;
            cancel.Click += delegate { if (running) CancelInstall(); else Close(); };
            FormClosing += delegate(object sender, FormClosingEventArgs e) {
                if (running) { e.Cancel = true; CancelInstall(); }
            };
        }

        void CancelInstall() {
            cancel.Enabled = false;
            status.Text = "正在取消，请稍候…";
            stop.Cancel();
        }

        async void Start(object sender, EventArgs args) {
            if (running || !consent.Checked) return;
            running = true;
            consent.Enabled = install.Enabled = false;
            try {
                await Task.Run(() => setup.Install((n, text) => {
                    BeginInvoke(new Action(() => {
                        if (running && !stop.IsCancellationRequested) {
                            progress.Value = n;
                            status.Text = (n < setup.Count ? (n+1) + " / " + setup.Count + "    " : "") + text;
                        }
                    }));
                }, stop.Token));
                Success = true;
                progress.Value = progress.Maximum;
                status.Text = setup.Desktop ? "安装完成。请关闭本窗口，打开 PaperGuard.exe。"
                                           : "运行环境安装完成。请关闭本窗口，按 Skills 包说明安装技能。";
            } catch (Exception ex) {
                status.ForeColor = Color.FromArgb(151, 60, 36);
                status.Text = stop.IsCancellationRequested ? "已取消，未启用新环境。" : Program.Error(ex);
            } finally {
                running = false;
                install.Visible = false;
                cancel.Enabled = true; cancel.Text = "关闭";
                cancel.Left = 520; cancel.Focus();
            }
        }
    }

    static class Program {
        static void Message(bool error, string text) {
            if (error ? Console.IsErrorRedirected : Console.IsOutputRedirected) {
                byte[] data = new UTF8Encoding(false).GetBytes(text + Environment.NewLine);
                Stream stream = error ? Console.OpenStandardError() : Console.OpenStandardOutput();
                stream.Write(data, 0, data.Length);
                stream.Flush();
            } else {
                (error ? Console.Error : Console.Out).WriteLine(text);
            }
        }

        internal static string Error(Exception ex) {
            if (ex is SetupFailure) return ex.Message;
            if (ex is OperationCanceledException) return "已取消安装。";
            if (ex is WebException) return "下载失败，请确认能直连官方 HTTPS 站点。错误 " + ((WebException)ex).Status;
            if (ex is PathTooLongException) return "路径过长。请解压至较短的本地目录。";
            if (ex is UnauthorizedAccessException) return "无法写入。请在可写的本机目录解压完整程序包。";
            if (ex is IOException) return "读写失败。请检查磁盘空间、占用、路径长度和包完整性。";
            return "安装未完成。请检查完整安装包。错误 " + ex.GetType().Name;
        }

        [STAThread]
        static int Main(string[] args) {
            bool cli = args.Length != 0;
            try {
                if (cli) {
                    string cache = null;
                    if (args.Length == 2 && args[0] == "--cache") cache = args[1];
                    else if (args.Length != 1 || args[0] != "--test-online")
                        throw new SetupFailure("仅支持 --cache <dir> 或 --test-online。");
                    var setup = new Installer(cache);
                    setup.Install((count, msg) => { }, CancellationToken.None);
                    Message(false, "OK  " + setup.Count + " verified packages");
                    return 0;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (var form = new SetupForm(new Installer(null))) {
                    Application.Run(form);
                    return form.Success ? 0 : 1;
                }
            } catch (Exception ex) {
                if (cli) Message(true, Error(ex));
                else MessageBox.Show(Error(ex), "PaperGuard", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 2;
            }
        }
    }
}
