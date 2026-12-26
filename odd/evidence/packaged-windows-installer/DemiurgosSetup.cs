using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;

class InstallerForm : Form
{
    private const string FooterMagic = "DMGSFX01";
    private readonly string installRoot;
    private readonly string autoResultPath;

    private Panel headerPanel;
    private Panel bodyPanel;
    private Panel footerPanel;
    private Panel pageWelcome;
    private Panel pageConfirm;
    private Panel pageProgress;
    private Panel pageFinish;

    private Label lblStatus;
    private Label lblDetail;
    private Label lblPercent;
    private Label lblFinishTitle;
    private Label lblFinishBody;
    private ProgressBar progressBar;
    private Button btnBack;
    private Button btnNext;
    private Button btnCancel;
    private Button btnFinish;
    private CheckBox chkLaunch;

    private System.Windows.Forms.Timer timer;
    private Thread worker;
    private Process child;
    private volatile bool running;
    private bool success;
    private int currentPage;

    private string tempDir;
    private string progressFile;
    private string logFile;
    private readonly StringBuilder childLog = new StringBuilder();

    private int displayed;
    private int stageStart;
    private int stageCap;
    private int stageSeconds;
    private DateTime stageBegan = DateTime.MinValue;
    private string stageMessage = "";
    private string lastProgressLine = "";
    private string stageDir;
    private bool autoClose;
    public int ExitCodeValue;

    public InstallerForm()
    {
        installRoot = Environment.GetEnvironmentVariable("DEMIURGOS_HOME");
        if (string.IsNullOrEmpty(installRoot))
        {
            installRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Demiurgos");
        }
        autoResultPath = Environment.GetEnvironmentVariable("DEMIURGOS_WIZARD_AUTO_RESULT");
        autoClose = !string.IsNullOrEmpty(autoResultPath);
        BuildUi();
        if (autoClose)
        {
            this.Shown += delegate { StartInstall(); };
        }
    }

    private static Label MakeLabel(string text, int x, int y, int w, int h, float size, FontStyle style)
    {
        var lbl = new Label();
        lbl.Text = text;
        lbl.Location = new Point(x, y);
        lbl.Size = new Size(w, h);
        lbl.Font = new Font("Segoe UI", size, style);
        lbl.ForeColor = Color.FromArgb(24, 24, 24);
        lbl.BackColor = Color.Transparent;
        return lbl;
    }

    private static Button MakeButton(string text, int x, int y, int w)
    {
        var btn = new Button();
        btn.Text = text;
        btn.Location = new Point(x, y);
        btn.Size = new Size(w, 30);
        btn.FlatStyle = FlatStyle.System;
        btn.Font = new Font("Segoe UI", 9F);
        return btn;
    }

    private static Panel MakePage()
    {
        return new Panel { Location = new Point(26, 12), Size = new Size(568, 250), BackColor = Color.White };
    }

    private void BuildUi()
    {
        this.Text = "Instalador de Demiurgos";
        this.ClientSize = new Size(620, 436);
        this.FormBorderStyle = FormBorderStyle.FixedSingle;
        this.MaximizeBox = false;
        this.MinimizeBox = true;
        this.StartPosition = FormStartPosition.CenterScreen;
        this.BackColor = Color.White;
        this.Font = new Font("Segoe UI", 9F);
        try { this.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

        headerPanel = new Panel { Location = new Point(0, 0), Size = new Size(620, 84), BackColor = Color.White };
        this.Controls.Add(headerPanel);
        var lineTop = new Panel { Location = new Point(0, 84), Size = new Size(620, 1), BackColor = Color.FromArgb(215, 215, 215) };
        this.Controls.Add(lineTop);

        bodyPanel = new Panel { Location = new Point(0, 85), Size = new Size(620, 281), BackColor = Color.White };
        this.Controls.Add(bodyPanel);
        var lineBottom = new Panel { Location = new Point(0, 366), Size = new Size(620, 1), BackColor = Color.FromArgb(215, 215, 215) };
        this.Controls.Add(lineBottom);

        footerPanel = new Panel { Location = new Point(0, 367), Size = new Size(620, 69), BackColor = Color.FromArgb(244, 244, 244) };
        this.Controls.Add(footerPanel);

        try
        {
            if (this.Icon != null)
            {
                var pic = new PictureBox();
                pic.Image = new Icon(this.Icon, 48, 48).ToBitmap();
                pic.Location = new Point(26, 18);
                pic.Size = new Size(48, 48);
                pic.SizeMode = PictureBoxSizeMode.Zoom;
                headerPanel.Controls.Add(pic);
            }
            var title = MakeLabel("Instalador de Demiurgos", 88, 14, 500, 30, 15.5F, FontStyle.Bold);
            headerPanel.Controls.Add(title);
            var subtitle = MakeLabel("Instalación sin conexión: todo lo necesario ya está incluido.", 90, 46, 500, 24, 9F, FontStyle.Regular);
            subtitle.ForeColor = Color.FromArgb(80, 80, 80);
            headerPanel.Controls.Add(subtitle);
        }
        catch { }

        BuildWelcomePage();
        BuildConfirmPage();
        BuildProgressPage();
        BuildFinishPage();

        btnCancel = MakeButton("Cancelar", 16, 20, 92);
        btnBack = MakeButton("< Atrás", 392, 20, 98);
        btnNext = MakeButton("Siguiente >", 498, 20, 104);
        btnFinish = MakeButton("Finalizar", 498, 20, 104);
        footerPanel.Controls.Add(btnCancel);
        footerPanel.Controls.Add(btnBack);
        footerPanel.Controls.Add(btnNext);
        footerPanel.Controls.Add(btnFinish);

        btnCancel.Click += delegate { if (!running) this.Close(); };
        btnBack.Click += delegate { ShowPage(0); };
        btnNext.Click += delegate
        {
            if (currentPage == 0) ShowPage(1);
            else if (currentPage == 1) StartInstall();
        };
        btnFinish.Click += delegate
        {
            if (running) return;
            if (success && chkLaunch != null && chkLaunch.Checked) LaunchApp();
            this.Close();
        };

        this.AcceptButton = btnNext;
        this.CancelButton = btnCancel;
        ShowPage(0);
    }

    private void BuildWelcomePage()
    {
        pageWelcome = MakePage();
        pageWelcome.Controls.Add(MakeLabel("Bienvenido al asistente de instalación", 0, 4, 560, 30, 12.5F, FontStyle.Bold));
        pageWelcome.Controls.Add(MakeLabel(
            "Este asistente instalará Demiurgos en este equipo.\n\n" +
            "La instalación no necesita conexión a internet: todo lo necesario ya está incluido.",
            0, 46, 560, 82, 9.5F, FontStyle.Regular));
        pageWelcome.Controls.Add(MakeLabel(
            "Al finalizar tendrás un acceso directo en el escritorio y en el menú Inicio.\n" +
            "Se instalará para el usuario actual. Windows puede pedir un único permiso de administrador.",
            0, 134, 560, 58, 9F, FontStyle.Regular));
        pageWelcome.Controls.Add(MakeLabel("Se instalará en:", 0, 194, 560, 18, 9F, FontStyle.Bold));
        var pathBox = new TextBox();
        pathBox.Text = installRoot;
        pathBox.Location = new Point(0, 214);
        pathBox.Size = new Size(560, 24);
        pathBox.ReadOnly = true;
        pageWelcome.Controls.Add(pathBox);
        bodyPanel.Controls.Add(pageWelcome);
    }

    private void BuildConfirmPage()
    {
        pageConfirm = MakePage();
        pageConfirm.Controls.Add(MakeLabel("Listo para instalar", 0, 4, 560, 30, 12.5F, FontStyle.Bold));
        pageConfirm.Controls.Add(MakeLabel("Selecciona Instalar para comenzar. Esto es lo que se hará:", 0, 46, 560, 24, 9.5F, FontStyle.Regular));
        pageConfirm.Controls.Add(MakeLabel(
            "  - Instalar Demiurgos y crear los accesos directos\n" +
            "  - Preparar el espacio para tus mundos\n" +
            "  - Dejar el asistente listo para usar",
            12, 78, 548, 96, 9.5F, FontStyle.Regular));
        pageConfirm.Controls.Add(MakeLabel(
            "La instalación es para el usuario actual y no usa internet.",
            0, 184, 560, 22, 9F, FontStyle.Regular));
        bodyPanel.Controls.Add(pageConfirm);
    }

    private void BuildProgressPage()
    {
        pageProgress = MakePage();
        pageProgress.Controls.Add(MakeLabel("Instalando Demiurgos", 0, 4, 560, 30, 12.5F, FontStyle.Bold));
        lblStatus = MakeLabel("Preparando la instalación...", 0, 46, 560, 44, 9.5F, FontStyle.Regular);
        pageProgress.Controls.Add(lblStatus);
        progressBar = new ProgressBar();
        progressBar.Location = new Point(0, 98);
        progressBar.Size = new Size(560, 26);
        progressBar.Minimum = 0;
        progressBar.Maximum = 100;
        progressBar.Style = ProgressBarStyle.Continuous;
        pageProgress.Controls.Add(progressBar);
        lblPercent = MakeLabel("0 %", 480, 132, 80, 22, 9.5F, FontStyle.Bold);
        lblPercent.TextAlign = ContentAlignment.MiddleRight;
        pageProgress.Controls.Add(lblPercent);
        lblDetail = MakeLabel("La instalación puede tardar unos minutos. No cierres esta ventana.", 0, 132, 470, 22, 9F, FontStyle.Regular);
        lblDetail.ForeColor = Color.FromArgb(90, 90, 90);
        pageProgress.Controls.Add(lblDetail);
        bodyPanel.Controls.Add(pageProgress);
    }

    private void BuildFinishPage()
    {
        pageFinish = MakePage();
        lblFinishTitle = MakeLabel("Instalación completada", 0, 4, 560, 30, 12.5F, FontStyle.Bold);
        pageFinish.Controls.Add(lblFinishTitle);
        lblFinishBody = MakeLabel("", 0, 46, 560, 120, 9.5F, FontStyle.Regular);
        pageFinish.Controls.Add(lblFinishBody);
        chkLaunch = new CheckBox();
        chkLaunch.Text = "Abrir Demiurgos ahora";
        chkLaunch.Location = new Point(0, 176);
        chkLaunch.Size = new Size(300, 24);
        chkLaunch.Checked = true;
        pageFinish.Controls.Add(chkLaunch);
        bodyPanel.Controls.Add(pageFinish);
    }

    private void ShowPage(int page)
    {
        currentPage = page;
        pageWelcome.Visible = page == 0;
        pageConfirm.Visible = page == 1;
        pageProgress.Visible = page == 2;
        pageFinish.Visible = page == 3;
        btnBack.Visible = page == 1;
        btnCancel.Visible = page == 0 || page == 1;
        btnNext.Visible = page == 0 || page == 1;
        btnNext.Text = page == 0 ? "Siguiente >" : "Instalar";
        btnFinish.Visible = page == 3;
        AcceptButton = page == 3 ? btnFinish : btnNext;
        if (page == 3) btnFinish.Focus();
        else if (page == 0) btnNext.Focus();
    }

    private void OnUi(Action action)
    {
        try
        {
            if (this.IsDisposed) return;
            if (this.InvokeRequired) this.BeginInvoke(action);
            else action();
        }
        catch { }
    }

    private void AppendLog(string line)
    {
        lock (childLog)
        {
            childLog.AppendLine(line);
        }
    }

    private void StartInstall()
    {
        if (running) return;
        running = true;
        success = false;
        this.ControlBox = false;
        displayed = 0;
        lastProgressLine = "";
        stageBegan = DateTime.MinValue;
        ShowPage(2);
        progressBar.Style = ProgressBarStyle.Marquee;
        progressBar.MarqueeAnimationSpeed = 30;
        lblStatus.Text = "Preparando la instalación...";
        lblPercent.Text = "";
        lblDetail.Text = "La instalación puede tardar unos minutos. No cierres esta ventana.";
        timer = new System.Windows.Forms.Timer();
        timer.Interval = 200;
        timer.Tick += delegate { OnTick(); };
        timer.Start();
        worker = new Thread(WorkerMain);
        worker.IsBackground = true;
        worker.Start();
    }

    private static void RunTool(string file, string args)
    {
        var psi = new ProcessStartInfo(file, args);
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        using (var p = Process.Start(psi))
        {
            p.WaitForExit();
            if (p.ExitCode != 0) throw new Exception(file + " fallo con codigo " + p.ExitCode);
        }
    }

    private void ExtractPayload(string zipPath)
    {
        string exe = Process.GetCurrentProcess().MainModule.FileName;
        long length = new FileInfo(exe).Length;
        if (length < 16) throw new Exception("ejecutable invalido");
        byte[] footer = new byte[16];
        using (var fs = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            fs.Seek(-16, SeekOrigin.End);
            fs.Read(footer, 0, 16);
        }
        string magic = Encoding.ASCII.GetString(footer, 8, 8);
        if (magic != FooterMagic) throw new Exception("no se encontro el payload del instalador");
        long payloadLength = 0;
        for (int i = 0; i < 8; i++) payloadLength |= ((long)footer[i]) << (8 * i);
        long payloadStart = length - 16 - payloadLength;
        if (payloadStart < 0 || payloadLength <= 0) throw new Exception("payload invalido");
        using (var src = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (var dst = new FileStream(zipPath, FileMode.Create, FileAccess.Write))
        {
            src.Seek(payloadStart, SeekOrigin.Begin);
            byte[] buffer = new byte[1024 * 1024];
            long left = payloadLength;
            while (left > 0)
            {
                int want = (int)Math.Min((long)buffer.Length, left);
                int read = src.Read(buffer, 0, want);
                if (read <= 0) throw new Exception("payload incompleto");
                dst.Write(buffer, 0, read);
                left -= read;
            }
        }
    }

    private static void EnsureLongPaths()
    {
        try
        {
            using (var key = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(
                @"SYSTEM\CurrentControlSet\Control\FileSystem", true))
            {
                if (key == null) return;
                object current = key.GetValue("LongPathsEnabled");
                if (current == null || Convert.ToInt32(current) != 1)
                {
                    key.SetValue("LongPathsEnabled", 1, Microsoft.Win32.RegistryValueKind.DWord);
                }
            }
        }
        catch { }
    }

    private void WorkerMain()
    {
        int code = 1;
        string error = null;
        try
        {
            tempDir = Path.Combine(Path.GetTempPath(), "DemiurgosInstaller-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Directory.CreateDirectory(tempDir);
            string zip = Path.Combine(tempDir, "payload.zip");
            logFile = Path.Combine(tempDir, "install.log");
            progressFile = Path.Combine(tempDir, "progress.txt");
            EnsureLongPaths();
            ExtractPayload(zip);
            Directory.CreateDirectory(installRoot);
            stageDir = Path.Combine(installRoot, ".setup-" + Guid.NewGuid().ToString("N").Substring(0, 8));
            Directory.CreateDirectory(stageDir);
            RunTool("tar.exe", "-xf \"" + zip + "\" -C \"" + stageDir + "\"");
            string script = Path.Combine(stageDir, "install-offline.ps1");
            if (!File.Exists(script)) throw new Exception("falta install-offline.ps1 en el payload");
            var psi = new ProcessStartInfo("powershell.exe",
                "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\" -PayloadDir \"" + stageDir + "\" -InstallRoot \"" + installRoot + "\" -ProgressFile \"" + progressFile + "\"");
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            child = new Process();
            child.StartInfo = psi;
            child.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) AppendLog(e.Data); };
            child.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) AppendLog(e.Data); };
            child.Start();
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
            while (!child.WaitForExit(150)) { }
            child.WaitForExit();
            code = child.ExitCode;
            if (code != 0) error = "el instalador interno termino con codigo " + code;
        }
        catch (Exception ex)
        {
            code = 1;
            error = ex.Message;
        }
        int finalCode = code;
        string finalError = error;
        OnUi(delegate { HandleFinished(finalCode, finalError); });
    }

    private void HandleFinished(int code, string error)
    {
        if (timer != null) timer.Stop();
        running = false;
        success = code == 0;
        ExitCodeValue = code == 0 ? 0 : 1;
        this.ControlBox = true;
        string logText;
        lock (childLog) { logText = childLog.ToString(); }
        try { File.WriteAllText(Path.Combine(Path.GetTempPath(), "Demiurgos-instalador.log"), logText, Encoding.UTF8); } catch { }
        try { if (!string.IsNullOrEmpty(progressFile) && File.Exists(progressFile)) File.Copy(progressFile, Path.Combine(Path.GetTempPath(), "Demiurgos-instalador-progress.log"), true); } catch { }
        if (!success)
        {
            try
            {
                string targetLog = Path.Combine(Path.GetTempPath(), "Demiurgos-instalador-error.log");
                File.WriteAllText(targetLog, logText + "\r\n" + (error ?? ""), Encoding.UTF8);
            }
            catch { }
        }
        if (success)
        {
            lblFinishTitle.Text = "Instalación completada";
            lblFinishTitle.ForeColor = Color.FromArgb(0, 105, 60);
            lblFinishBody.Text = "Demiurgos se instaló correctamente en:\n" + installRoot +
                "\n\nYa puedes abrirlo desde el acceso directo del escritorio o del menú Inicio.";
            chkLaunch.Visible = true;
            btnFinish.Text = "Finalizar";
        }
        else
        {
            lblFinishTitle.Text = "No se pudo completar la instalación";
            lblFinishTitle.ForeColor = Color.FromArgb(170, 30, 30);
            lblFinishBody.Text = "No se pudo completar la instalación.\n\nCierra esta ventana y vuelve a intentarlo. Si el problema continúa, comunícate con soporte.";
            chkLaunch.Visible = false;
            btnFinish.Text = "Cerrar";
        }
        ShowPage(3);
        btnFinish.Enabled = true;
        btnFinish.Focus();
        if (success && !string.IsNullOrEmpty(stageDir))
        {
            try { Directory.Delete(stageDir, true); } catch { }
        }
        if (success && !string.IsNullOrEmpty(tempDir))
        {
            try { Directory.Delete(tempDir, true); } catch { }
        }
        if (autoClose)
        {
            try { File.WriteAllText(autoResultPath, success ? "0" : "1"); } catch { }
            this.Close();
        }
    }

    private void OnTick()
    {
        if (!string.IsNullOrEmpty(progressFile))
        {
            try
            {
                if (File.Exists(progressFile))
                {
                    string[] lines = File.ReadAllLines(progressFile);
                    for (int i = lines.Length - 1; i >= 0; i--)
                    {
                        string line = lines[i].Trim();
                        if (line.Length > 0)
                        {
                            if (line != lastProgressLine)
                            {
                                lastProgressLine = line;
                                ProcessProgressLine(line);
                            }
                            break;
                        }
                    }
                }
            }
            catch { }
        }
        if (stageBegan != DateTime.MinValue && stageCap > stageStart)
        {
            double elapsed = (DateTime.Now - stageBegan).TotalSeconds;
            int span = stageCap - stageStart;
            double fraction = Math.Min(1.0, elapsed / Math.Max(1.0, (double)stageSeconds));
            int target = stageStart + (int)Math.Floor((span - 1) * fraction);
            if (target > displayed)
            {
                displayed = Math.Min(100, target);
                try { progressBar.Value = displayed; } catch { }
                lblPercent.Text = displayed + " %";
            }
            lblStatus.Text = stageMessage + "  (" + ((int)elapsed).ToString() + " s)";
        }
    }

    private void ProcessProgressLine(string line)
    {
        string[] parts = line.Split('|');
        if (parts.Length >= 3 && parts[0] == "P")
        {
            int pct;
            if (!int.TryParse(parts[1], out pct)) return;
            stageBegan = DateTime.MinValue;
            if (progressBar.Style != ProgressBarStyle.Continuous)
            {
                progressBar.Style = ProgressBarStyle.Continuous;
                progressBar.MarqueeAnimationSpeed = 0;
            }
            displayed = Math.Max(displayed, Math.Min(100, pct));
            try { progressBar.Value = displayed; } catch { }
            lblPercent.Text = displayed + " %";
            lblStatus.Text = parts[2];
        }
        else if (parts.Length >= 5 && parts[0] == "S")
        {
            int pct, cap, secs;
            if (!int.TryParse(parts[1], out pct) || !int.TryParse(parts[2], out cap) || !int.TryParse(parts[3], out secs)) return;
            stageStart = Math.Max(0, Math.Min(100, pct));
            stageCap = Math.Max(stageStart + 1, Math.Min(100, cap));
            stageSeconds = Math.Max(1, secs);
            stageMessage = parts[4];
            stageBegan = DateTime.Now;
            if (progressBar.Style != ProgressBarStyle.Continuous)
            {
                progressBar.Style = ProgressBarStyle.Continuous;
                progressBar.MarqueeAnimationSpeed = 0;
            }
            displayed = Math.Max(displayed, stageStart);
            try { progressBar.Value = displayed; } catch { }
            lblPercent.Text = displayed + " %";
            lblStatus.Text = stageMessage;
        }
        else if (parts.Length >= 2 && parts[0] == "E")
        {
            lblStatus.Text = parts[1];
            stageBegan = DateTime.MinValue;
        }
    }

    private void LaunchApp()
    {
        try
        {
            string startScript = Path.Combine(installRoot, "current\\scripts\\start-demiurgos.ps1");
            if (File.Exists(startScript))
            {
                var psi = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -File \"" + startScript + "\" start");
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                Process.Start(psi);
            }
        }
        catch { }
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var form = new InstallerForm();
        Application.Run(form);
        return form.ExitCodeValue;
    }
}
