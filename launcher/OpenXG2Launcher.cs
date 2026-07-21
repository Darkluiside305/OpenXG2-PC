using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("OpenXG2 Launcher")]
[assembly: AssemblyDescription("Texture pack switch launcher for Extreme-G 2")]
[assembly: AssemblyCompany("OpenXG2")]
[assembly: AssemblyProduct("OpenXG2 Launcher")]
[assembly: AssemblyVersion("1.3.1.0")]
[assembly: AssemblyFileVersion("1.3.1.0")]

namespace OpenXG2
{
    internal enum TextureMode
    {
        Original,
        Hd
    }

    internal enum ViewDistanceMode
    {
        Original,
        Extended,
        Maximum
    }

    internal sealed class ControllerPreset
    {
        public const string CurrentId = "Current";
        public const string RegistryKey =
            @"HKCU\Software\Classes\VirtualStore\MACHINE\SOFTWARE\Wow6432Node\Acclaim Entertainment\XGII\1.00";

        public readonly string Id;
        public readonly string DisplayName;
        public readonly string FileName;
        public readonly string Description;

        public ControllerPreset(
            string id,
            string displayName,
            string fileName,
            string description)
        {
            Id = id;
            DisplayName = displayName;
            FileName = fileName;
            Description = description;
        }

        public string ResolvePath(string gameDirectory)
        {
            if (string.IsNullOrEmpty(FileName))
            {
                return string.Empty;
            }
            return Path.Combine(gameDirectory, "Control Configs", FileName);
        }

        public override string ToString()
        {
            return DisplayName;
        }

        public static ControllerPreset[] GetAll()
        {
            return new ControllerPreset[]
            {
                new ControllerPreset(
                    CurrentId,
                    "Keep current settings",
                    string.Empty,
                    "Leave the existing game mapping unchanged."),
                new ControllerPreset(
                    "OriginalKeyboard",
                    "Original Keyboard",
                    "Original Keyboard.reg",
                    "The keyboard layout documented by the original PC release."),
                new ControllerPreset(
                    "UpdatedKeyboard",
                    "Updated Keyboard",
                    "Updated Keyboard.reg",
                    "A revised keyboard layout supplied with the Steam release."),
                new ControllerPreset(
                    "Xbox",
                    "Xbox Controller",
                    "Xbox.reg",
                    "The bundled Xbox-style DirectInput mapping."),
                new ControllerPreset(
                    "PS4",
                    "PS4 Controller",
                    "PS4.reg",
                    "The bundled PlayStation-style DirectInput mapping.")
            };
        }

        public static ControllerPreset Find(string id)
        {
            foreach (ControllerPreset preset in GetAll())
            {
                if (preset.Id.Equals(id, StringComparison.OrdinalIgnoreCase))
                {
                    return preset;
                }
            }
            return GetAll()[0];
        }
    }

    internal static class ControllerPresetStore
    {
        public static string BackupPath
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "OpenXG2",
                    "controller-backup.reg");
            }
        }

        public static bool TryApply(
            ControllerPreset preset,
            string gameDirectory,
            out string error)
        {
            error = string.Empty;
            if (preset == null || preset.Id == ControllerPreset.CurrentId)
            {
                return true;
            }

            string presetPath = preset.ResolvePath(gameDirectory);
            if (!File.Exists(presetPath))
            {
                error = "The preset file was not found:\r\n" + presetPath;
                return false;
            }
            if (!IsSafePresetFile(presetPath))
            {
                error = "The preset does not contain the expected Extreme-G 2 controller registry key.";
                return false;
            }

            TryBackupCurrentMapping();
            int exitCode;
            string output;
            if (!TryRunReg(
                "import \"" + presetPath + "\"",
                out exitCode,
                out output) || exitCode != 0)
            {
                error = "Windows could not import the controller preset.";
                if (!string.IsNullOrWhiteSpace(output))
                {
                    error += "\r\n\r\n" + output.Trim();
                }
                return false;
            }
            return true;
        }

        public static bool TryRestoreBackup(out string error)
        {
            error = string.Empty;
            if (!File.Exists(BackupPath))
            {
                error = "No controller backup has been created yet.";
                return false;
            }
            if (!IsSafePresetFile(BackupPath))
            {
                error = "The controller backup does not contain the expected Extreme-G 2 registry key.";
                return false;
            }

            int exitCode;
            string output;
            if (!TryRunReg(
                "import \"" + BackupPath + "\"",
                out exitCode,
                out output) || exitCode != 0)
            {
                error = "Windows could not restore the controller backup.";
                if (!string.IsNullOrWhiteSpace(output))
                {
                    error += "\r\n\r\n" + output.Trim();
                }
                return false;
            }
            return true;
        }

        private static bool IsSafePresetFile(string path)
        {
            string text;
            try
            {
                text = File.ReadAllText(path);
            }
            catch
            {
                return false;
            }

            string normalized = text.ToUpperInvariant();
            string expectedKey =
                "[HKEY_CURRENT_USER\\SOFTWARE\\CLASSES\\VIRTUALSTORE\\MACHINE\\SOFTWARE\\WOW6432NODE\\ACCLAIM ENTERTAINMENT\\XGII\\1.00]";
            return normalized.Contains(expectedKey) &&
                normalized.Contains("\"CONT1DIGITAL\"") &&
                normalized.Contains("\"CONT1ANALOGUE\"");
        }

        private static void TryBackupCurrentMapping()
        {
            string directory = Path.GetDirectoryName(BackupPath);
            if (!Directory.Exists(directory))
            {
                Directory.CreateDirectory(directory);
            }

            int exitCode;
            string output;
            TryRunReg(
                "export \"" + ControllerPreset.RegistryKey + "\" \"" + BackupPath + "\" /y",
                out exitCode,
                out output);
        }

        private static bool TryRunReg(
            string arguments,
            out int exitCode,
            out string output)
        {
            exitCode = -1;
            output = string.Empty;
            try
            {
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = "reg.exe";
                startInfo.Arguments = arguments;
                startInfo.UseShellExecute = false;
                startInfo.CreateNoWindow = true;
                startInfo.RedirectStandardOutput = true;
                startInfo.RedirectStandardError = true;
                using (Process process = Process.Start(startInfo))
                {
                    output = process.StandardOutput.ReadToEnd() +
                        process.StandardError.ReadToEnd();
                    process.WaitForExit();
                    exitCode = process.ExitCode;
                }
                return true;
            }
            catch (Exception exception)
            {
                output = exception.Message;
                return false;
            }
        }
    }

    internal sealed class GameSettings
    {
        public int Width = 800;
        public int Height = 600;
        public int Device = 1;
        public int Adapter = 1;
        public int SpeedPercent = 90;
        public int TargetFps = 60;

        public string Arguments
        {
            get
            {
                return string.Format(
                    "-d{0} -i{1} -w{2} -h{3} -s{4}",
                    Device,
                    Adapter,
                    Width,
                    Height,
                    SpeedPercent);
            }
        }

        public static GameSettings Load(string gameDirectory)
        {
            GameSettings settings = new GameSettings();
            string path = Path.Combine(gameDirectory, "LauncherSave.txt");
            if (!File.Exists(path))
            {
                return settings;
            }

            foreach (string rawLine in File.ReadAllLines(path))
            {
                string line = rawLine.Trim();
                if (line.StartsWith("Resolution W:", StringComparison.OrdinalIgnoreCase))
                {
                    settings.Width = ParseBounded(
                        line.Substring("Resolution W:".Length),
                        settings.Width,
                        320,
                        7680);
                }
                else if (line.StartsWith("Resolution H:", StringComparison.OrdinalIgnoreCase))
                {
                    settings.Height = ParseBounded(
                        line.Substring("Resolution H:".Length),
                        settings.Height,
                        200,
                        4320);
                }
                else if (line.StartsWith("GPU:", StringComparison.OrdinalIgnoreCase))
                {
                    string value = line.Substring("GPU:".Length).Trim();
                    if (value.StartsWith("-i", StringComparison.OrdinalIgnoreCase))
                    {
                        value = value.Substring(2);
                    }
                    settings.Adapter = ParseBounded(value, settings.Adapter, 0, 9);
                }
                else if (line.StartsWith("CPU:", StringComparison.OrdinalIgnoreCase))
                {
                    settings.SpeedPercent = ParseBounded(
                        line.Substring("CPU:".Length),
                        settings.SpeedPercent,
                        20,
                        200);
                }
            }
            return settings;
        }

        public static bool TryParseResolution(string text, out int width, out int height)
        {
            width = 0;
            height = 0;
            if (string.IsNullOrWhiteSpace(text))
            {
                return false;
            }

            string normalized = text.Replace(" ", string.Empty).ToLowerInvariant();
            int separator = normalized.IndexOf('x');
            if (separator <= 0 || separator >= normalized.Length - 1)
            {
                return false;
            }

            return int.TryParse(normalized.Substring(0, separator), out width) &&
                int.TryParse(normalized.Substring(separator + 1), out height) &&
                width >= 320 && width <= 7680 &&
                height >= 200 && height <= 4320;
        }

        public bool TrySaveResolution(string gameDirectory)
        {
            try
            {
                string path = Path.Combine(gameDirectory, "LauncherSave.txt");
                List<string> lines = File.Exists(path)
                    ? new List<string>(File.ReadAllLines(path))
                    : new List<string>();
                bool widthWritten = false;
                bool heightWritten = false;

                for (int index = 0; index < lines.Count; ++index)
                {
                    string line = lines[index].Trim();
                    if (line.StartsWith("Resolution W:", StringComparison.OrdinalIgnoreCase))
                    {
                        lines[index] = "Resolution W: " + Width;
                        widthWritten = true;
                    }
                    else if (line.StartsWith("Resolution H:", StringComparison.OrdinalIgnoreCase))
                    {
                        lines[index] = "Resolution H: " + Height;
                        heightWritten = true;
                    }
                }

                if (!widthWritten)
                {
                    lines.Add("Resolution W: " + Width);
                }
                if (!heightWritten)
                {
                    lines.Add("Resolution H: " + Height);
                }
                File.WriteAllLines(path, lines.ToArray(), Encoding.ASCII);
                return true;
            }
            catch (IOException)
            {
                return false;
            }
            catch (UnauthorizedAccessException)
            {
                return false;
            }
        }

        private static int ParseBounded(string text, int fallback, int minimum, int maximum)
        {
            int value;
            if (!int.TryParse(text.Trim(), out value) || value < minimum || value > maximum)
            {
                return fallback;
            }
            return value;
        }
    }

    internal sealed class LauncherSettings
    {
        public TextureMode Mode = TextureMode.Original;
        public ViewDistanceMode ViewDistance = ViewDistanceMode.Extended;
        public int TargetFps = 60;
        public int ResolutionWidth;
        public int ResolutionHeight;
        public string PackRoot;
        public string ControllerPresetId = ControllerPreset.CurrentId;

        public static string SettingsPath
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "OpenXG2",
                    "launcher.ini");
            }
        }

        public static string DefaultPackRoot
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "OpenXG2",
                    "texture_pack");
            }
        }

        public static LauncherSettings Load()
        {
            LauncherSettings settings = new LauncherSettings();
            settings.PackRoot = DefaultPackRoot;
            string path = SettingsPath;
            if (!File.Exists(path))
            {
                return settings;
            }

            foreach (string rawLine in File.ReadAllLines(path))
            {
                int separator = rawLine.IndexOf('=');
                if (separator <= 0)
                {
                    continue;
                }
                string key = rawLine.Substring(0, separator).Trim();
                string value = rawLine.Substring(separator + 1).Trim();
                if (key.Equals("TextureMode", StringComparison.OrdinalIgnoreCase))
                {
                    settings.Mode = value.Equals("HD", StringComparison.OrdinalIgnoreCase)
                        ? TextureMode.Hd
                        : TextureMode.Original;
                }
                else if (key.Equals("TexturePackRoot", StringComparison.OrdinalIgnoreCase) &&
                    value.Length > 0)
                {
                    settings.PackRoot = Environment.ExpandEnvironmentVariables(value);
                }
                else if (key.Equals("ViewDistance", StringComparison.OrdinalIgnoreCase))
                {
                    ViewDistanceMode parsedMode;
                    if (Enum.TryParse(value, true, out parsedMode))
                    {
                        settings.ViewDistance = parsedMode;
                    }
                }
                else if (key.Equals("TargetFps", StringComparison.OrdinalIgnoreCase))
                {
                    settings.TargetFps = ParseTargetFps(value, settings.TargetFps);
                }
                else if (key.Equals("ResolutionWidth", StringComparison.OrdinalIgnoreCase))
                {
                    settings.ResolutionWidth = ParseBounded(value, 0, 320, 7680);
                }
                else if (key.Equals("ResolutionHeight", StringComparison.OrdinalIgnoreCase))
                {
                    settings.ResolutionHeight = ParseBounded(value, 0, 200, 4320);
                }
                else if (key.Equals("ControllerPreset", StringComparison.OrdinalIgnoreCase))
                {
                    settings.ControllerPresetId = ControllerPreset.Find(value).Id;
                }
            }
            return settings;
        }

        private static int ParseBounded(string value, int fallback, int minimum, int maximum)
        {
            int parsed;
            return int.TryParse(value.Trim(), out parsed) && parsed >= minimum && parsed <= maximum
                ? parsed
                : fallback;
        }

        private static int ParseTargetFps(string value, int fallback)
        {
            int parsed;
            if (int.TryParse(value.Trim(), out parsed) &&
                (parsed == 30 || parsed == 60 || parsed == 120))
            {
                return parsed;
            }
            return fallback;
        }

        public void Save()
        {
            string path = SettingsPath;
            string directory = Path.GetDirectoryName(path);
            if (!Directory.Exists(directory))
            {
                Directory.CreateDirectory(directory);
            }
            File.WriteAllLines(
                path,
                new string[]
                {
                    "TextureMode=" + (Mode == TextureMode.Hd ? "HD" : "Original"),
                    "ViewDistance=" + ViewDistance,
                    "TargetFps=" + TargetFps,
                    "ResolutionWidth=" + ResolutionWidth,
                    "ResolutionHeight=" + ResolutionHeight,
                    "TexturePackRoot=" + PackRoot,
                    "ControllerPreset=" + ControllerPreset.Find(ControllerPresetId).Id
                },
                Encoding.ASCII);
        }

        public void ApplyResolution(GameSettings gameSettings)
        {
            if (ResolutionWidth >= 320 && ResolutionHeight >= 200)
            {
                gameSettings.Width = ResolutionWidth;
                gameSettings.Height = ResolutionHeight;
            }
        }
    }

    internal sealed class ResolutionOption
    {
        public readonly int Width;
        public readonly int Height;
        public bool IsDesktop;

        public ResolutionOption(int width, int height)
        {
            Width = width;
            Height = height;
        }

        public override string ToString()
        {
            return string.Format(
                "{0} x {1}{2}",
                Width,
                Height,
                IsDesktop ? " (desktop)" : string.Empty);
        }
    }

    internal sealed class PackStatus
    {
        public string Root;
        public string ReplacementDirectory;
        public string ManifestPath;
        public int ReplacementCount;
        public bool ManifestPresent;

        public bool Ready
        {
            get { return ManifestPresent && ReplacementCount > 0; }
        }

        public static PackStatus Inspect(string root)
        {
            PackStatus status = new PackStatus();
            status.Root = Path.GetFullPath(root);
            status.ReplacementDirectory = Path.Combine(status.Root, "replacements");
            status.ManifestPath = Path.Combine(status.Root, "installed-hd-manifest.json");
            status.ManifestPresent = File.Exists(status.ManifestPath);
            if (Directory.Exists(status.ReplacementDirectory))
            {
                status.ReplacementCount = Directory.GetFiles(
                    status.ReplacementDirectory,
                    "*.png",
                    SearchOption.TopDirectoryOnly).Length;
            }
            return status;
        }
    }

    internal sealed class ModeRadioButton : RadioButton
    {
        protected override void OnPaint(PaintEventArgs eventArgs)
        {
            if (Enabled)
            {
                base.OnPaint(eventArgs);
                return;
            }

            eventArgs.Graphics.Clear(BackColor);
            ControlPaint.DrawBorder(
                eventArgs.Graphics,
                ClientRectangle,
                Color.FromArgb(63, 73, 88),
                ButtonBorderStyle.Solid);
            TextRenderer.DrawText(
                eventArgs.Graphics,
                Text,
                Font,
                ClientRectangle,
                Color.FromArgb(119, 129, 143),
                TextFormatFlags.HorizontalCenter |
                    TextFormatFlags.VerticalCenter |
                    TextFormatFlags.SingleLine);
        }
    }

    internal static class LaunchContract
    {
        public static ProcessStartInfo Create(
            string gameDirectory,
            GameSettings gameSettings,
            TextureMode mode,
            ViewDistanceMode viewDistance,
            PackStatus packStatus)
        {
            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = Path.Combine(gameDirectory, "xg2pc.exe");
            startInfo.WorkingDirectory = gameDirectory;
            startInfo.Arguments = gameSettings.Arguments;
            startInfo.UseShellExecute = false;
            startInfo.EnvironmentVariables["SteamAppId"] = "582260";
            startInfo.EnvironmentVariables["SteamGameId"] = "582260";
            startInfo.EnvironmentVariables["OPENXG2_FPS"] =
                gameSettings.TargetFps.ToString();
            startInfo.EnvironmentVariables["OPENXG2_DRAW_DISTANCE"] =
                GetDrawDistance(viewDistance).ToString();
            startInfo.EnvironmentVariables["OPENXG2_FOG_SCALE"] =
                GetFogScale(viewDistance);
            startInfo.EnvironmentVariables["OPENXG2_TEXTURE_PACK"] =
                mode == TextureMode.Hd ? "1" : "0";
            if (mode == TextureMode.Hd)
            {
                startInfo.EnvironmentVariables["OPENXG2_TEXTURE_PACK_DIR"] =
                    packStatus.Root;
            }
            else
            {
                startInfo.EnvironmentVariables.Remove("OPENXG2_TEXTURE_PACK_DIR");
            }
            return startInfo;
        }

        private static int GetDrawDistance(ViewDistanceMode mode)
        {
            if (mode == ViewDistanceMode.Maximum)
            {
                return 18000;
            }
            return mode == ViewDistanceMode.Extended ? 12000 : 6000;
        }

        private static string GetFogScale(ViewDistanceMode mode)
        {
            if (mode == ViewDistanceMode.Maximum)
            {
                return "0.1";
            }
            return mode == ViewDistanceMode.Extended ? "0.15" : "0.2";
        }
    }

    internal static class NativeMethods
    {
        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr window);

        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr window, int command);

        public static void FocusProcessWindow(Process process)
        {
            for (int attempt = 0; attempt < 60; ++attempt)
            {
                if (process.HasExited)
                {
                    return;
                }
                process.Refresh();
                if (process.MainWindowHandle != IntPtr.Zero)
                {
                    ShowWindow(process.MainWindowHandle, 9);
                    SetForegroundWindow(process.MainWindowHandle);
                    return;
                }
                Thread.Sleep(100);
            }
        }
    }

    internal sealed class ControllerConfigForm : Form
    {
        private static readonly Color WindowColor = Color.FromArgb(16, 19, 25);
        private static readonly Color HeaderColor = Color.FromArgb(21, 26, 34);
        private static readonly Color SurfaceColor = Color.FromArgb(31, 37, 47);
        private static readonly Color PrimaryColor = Color.FromArgb(0, 184, 212);
        private static readonly Color MainTextColor = Color.FromArgb(239, 243, 247);
        private static readonly Color MutedTextColor = Color.FromArgb(159, 170, 184);
        private static readonly Color GoodColor = Color.FromArgb(87, 201, 137);
        private static readonly Color WarningColor = Color.FromArgb(238, 177, 67);

        private readonly string gameDirectory;
        private readonly string originalLauncher;
        private readonly LauncherSettings launcherSettings;
        private readonly ComboBox presetBox;
        private readonly Label descriptionLabel;
        private readonly Label pathLabel;
        private readonly Label statusLabel;
        private readonly Button applyButton;

        public ControllerConfigForm(string gameDirectory, LauncherSettings launcherSettings)
        {
            this.gameDirectory = gameDirectory;
            this.launcherSettings = launcherSettings;
            originalLauncher = Path.Combine(gameDirectory, "Play Extreme G-2.exe");

            Text = "OpenXG2 Controls";
            ClientSize = new Size(600, 310);
            MinimumSize = new Size(616, 349);
            MaximumSize = new Size(616, 349);
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            BackColor = WindowColor;
            ForeColor = MainTextColor;
            Font = new Font("Segoe UI", 9.0f, FontStyle.Regular, GraphicsUnit.Point);
            AutoScaleMode = AutoScaleMode.Dpi;

            Panel header = new Panel();
            header.Dock = DockStyle.Top;
            header.Height = 66;
            header.BackColor = HeaderColor;
            Controls.Add(header);

            Label title = new Label();
            title.Text = "CONTROL CONFIGURATION";
            title.Font = new Font("Segoe UI Semibold", 11.0f, FontStyle.Bold);
            title.ForeColor = MainTextColor;
            title.AutoSize = true;
            title.Location = new Point(24, 14);
            header.Controls.Add(title);

            Label subtitle = new Label();
            subtitle.Text = "Use the original DirectInput profiles shipped with the Steam release.";
            subtitle.ForeColor = MutedTextColor;
            subtitle.AutoSize = true;
            subtitle.Location = new Point(24, 38);
            header.Controls.Add(subtitle);

            Label presetLabel = new Label();
            presetLabel.Text = "Preset";
            presetLabel.ForeColor = MutedTextColor;
            presetLabel.AutoSize = false;
            presetLabel.Size = new Size(100, 26);
            presetLabel.Location = new Point(24, 91);
            Controls.Add(presetLabel);

            presetBox = new ComboBox();
            presetBox.DropDownStyle = ComboBoxStyle.DropDownList;
            presetBox.FlatStyle = FlatStyle.Flat;
            presetBox.BackColor = SurfaceColor;
            presetBox.ForeColor = MainTextColor;
            presetBox.Size = new Size(360, 26);
            presetBox.Location = new Point(136, 87);
            foreach (ControllerPreset preset in ControllerPreset.GetAll())
            {
                presetBox.Items.Add(preset);
            }
            presetBox.SelectedIndexChanged += PresetChanged;
            Controls.Add(presetBox);

            descriptionLabel = new Label();
            descriptionLabel.AutoSize = false;
            descriptionLabel.Size = new Size(536, 42);
            descriptionLabel.Location = new Point(24, 128);
            descriptionLabel.ForeColor = MainTextColor;
            Controls.Add(descriptionLabel);

            pathLabel = new Label();
            pathLabel.AutoSize = false;
            pathLabel.Size = new Size(536, 38);
            pathLabel.Location = new Point(24, 172);
            pathLabel.ForeColor = MutedTextColor;
            pathLabel.AutoEllipsis = true;
            Controls.Add(pathLabel);

            statusLabel = new Label();
            statusLabel.AutoSize = false;
            statusLabel.Size = new Size(536, 22);
            statusLabel.Location = new Point(24, 213);
            statusLabel.ForeColor = MutedTextColor;
            Controls.Add(statusLabel);

            Button originalButton = CreateButton("Original Launcher", 24, 250, 100);
            originalButton.Enabled = File.Exists(originalLauncher);
            originalButton.Click += OpenOriginalLauncher;
            Controls.Add(originalButton);

            Button folderButton = CreateButton("Preset Folder", 132, 250, 100);
            folderButton.Click += OpenPresetFolder;
            Controls.Add(folderButton);

            Button restoreButton = CreateButton("Restore Backup", 240, 250, 105);
            restoreButton.Click += RestoreBackup;
            Controls.Add(restoreButton);

            Button closeButton = CreateButton("Close", 353, 250, 70);
            closeButton.DialogResult = DialogResult.Cancel;
            Controls.Add(closeButton);

            applyButton = CreateButton("Apply Preset", 431, 250, 145);
            applyButton.BackColor = PrimaryColor;
            applyButton.ForeColor = Color.FromArgb(7, 24, 29);
            applyButton.Click += ApplyPreset;
            Controls.Add(applyButton);
            AcceptButton = applyButton;
            CancelButton = closeButton;

            ControllerPreset selected = ControllerPreset.Find(launcherSettings.ControllerPresetId);
            presetBox.SelectedIndex = FindPresetIndex(selected.Id);
            RefreshSelection();
        }

        private Button CreateButton(string text, int x, int y, int width)
        {
            Button button = new Button();
            button.Text = text;
            button.ForeColor = MainTextColor;
            button.BackColor = SurfaceColor;
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderColor = Color.FromArgb(70, 80, 96);
            button.FlatAppearance.BorderSize = 1;
            button.Cursor = Cursors.Hand;
            button.Size = new Size(width, 34);
            button.Location = new Point(x, y);
            return button;
        }

        private int FindPresetIndex(string id)
        {
            for (int index = 0; index < presetBox.Items.Count; ++index)
            {
                ControllerPreset preset = presetBox.Items[index] as ControllerPreset;
                if (preset != null && preset.Id.Equals(id, StringComparison.OrdinalIgnoreCase))
                {
                    return index;
                }
            }
            return 0;
        }

        private ControllerPreset SelectedPreset()
        {
            return presetBox.SelectedItem as ControllerPreset ?? ControllerPreset.GetAll()[0];
        }

        private void PresetChanged(object sender, EventArgs eventArgs)
        {
            RefreshSelection();
        }

        private void RefreshSelection()
        {
            ControllerPreset preset = SelectedPreset();
            string presetPath = preset.ResolvePath(gameDirectory);
            descriptionLabel.Text = preset.Description;
            if (preset.Id == ControllerPreset.CurrentId)
            {
                pathLabel.Text = "No registry changes will be made.";
                statusLabel.Text = "The current mapping remains active.";
                statusLabel.ForeColor = MutedTextColor;
                applyButton.Enabled = true;
                return;
            }

            pathLabel.Text = "Profile: " + presetPath;
            bool available = File.Exists(presetPath);
            statusLabel.Text = available
                ? "Profile available. Applying it backs up the current mapping first."
                : "Profile not found in this Steam installation.";
            statusLabel.ForeColor = available ? GoodColor : WarningColor;
            applyButton.Enabled = available;
        }

        private void ApplyPreset(object sender, EventArgs eventArgs)
        {
            ControllerPreset preset = SelectedPreset();
            string error;
            if (!ControllerPresetStore.TryApply(preset, gameDirectory, out error))
            {
                MessageBox.Show(
                    this,
                    error,
                    "OpenXG2 Controls",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return;
            }

            launcherSettings.ControllerPresetId = preset.Id;
            launcherSettings.Save();
            statusLabel.Text = preset.Id == ControllerPreset.CurrentId
                ? "Current controller settings selected."
                : "Controller preset applied successfully.";
            statusLabel.ForeColor = GoodColor;
            MessageBox.Show(
                this,
                preset.Id == ControllerPreset.CurrentId
                    ? "The current controller mapping was kept."
                    : "The controller preset was applied. Restart the game if it is currently running.",
                "OpenXG2 Controls",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information);
            DialogResult = DialogResult.OK;
        }

        private void OpenOriginalLauncher(object sender, EventArgs eventArgs)
        {
            try
            {
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = originalLauncher;
                startInfo.WorkingDirectory = gameDirectory;
                startInfo.UseShellExecute = true;
                Process.Start(startInfo);
            }
            catch (Exception exception)
            {
                MessageBox.Show(
                    this,
                    exception.Message,
                    "OpenXG2 Controls",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private void OpenPresetFolder(object sender, EventArgs eventArgs)
        {
            string folder = Path.Combine(gameDirectory, "Control Configs");
            if (!Directory.Exists(folder))
            {
                folder = gameDirectory;
            }
            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = "explorer.exe";
            startInfo.Arguments = "\"" + folder + "\"";
            startInfo.UseShellExecute = true;
            Process.Start(startInfo);
        }

        private void RestoreBackup(object sender, EventArgs eventArgs)
        {
            string error;
            if (!ControllerPresetStore.TryRestoreBackup(out error))
            {
                MessageBox.Show(
                    this,
                    error,
                    "OpenXG2 Controls",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
                return;
            }

            launcherSettings.ControllerPresetId = ControllerPreset.CurrentId;
            launcherSettings.Save();
            MessageBox.Show(
                this,
                "The last backed-up controller mapping was restored.",
                "OpenXG2 Controls",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information);
            DialogResult = DialogResult.OK;
        }
    }

    internal sealed class LauncherForm : Form
    {
        private static readonly Color WindowColor = Color.FromArgb(16, 19, 25);
        private static readonly Color HeaderColor = Color.FromArgb(21, 26, 34);
        private static readonly Color SurfaceColor = Color.FromArgb(31, 37, 47);
        private static readonly Color SurfaceSelectedColor = Color.FromArgb(20, 104, 126);
        private static readonly Color PrimaryColor = Color.FromArgb(0, 184, 212);
        private static readonly Color PrimaryHoverColor = Color.FromArgb(26, 202, 226);
        private static readonly Color MainTextColor = Color.FromArgb(239, 243, 247);
        private static readonly Color MutedTextColor = Color.FromArgb(159, 170, 184);
        private static readonly Color GoodColor = Color.FromArgb(87, 201, 137);
        private static readonly Color WarningColor = Color.FromArgb(238, 177, 67);

        private readonly string gameDirectory;
        private readonly string gameExecutable;
        private readonly string originalLauncher;
        private readonly string textureSweepExecutable;
        private readonly LauncherSettings launcherSettings;
        private readonly GameSettings gameSettings;
        private PackStatus packStatus;
        private readonly RadioButton originalModeButton;
        private readonly RadioButton hdModeButton;
        private readonly Label packStatusLabel;
        private readonly Label selectedModeLabel;
        private readonly ComboBox viewDistanceBox;
        private readonly ComboBox frameRateBox;
        private readonly ComboBox resolutionBox;
        private readonly Button launchButton;

        public LauncherForm(string gameDirectory)
        {
            this.gameDirectory = Path.GetFullPath(gameDirectory);
            gameExecutable = Path.Combine(this.gameDirectory, "xg2pc.exe");
            originalLauncher = Path.Combine(this.gameDirectory, "Play Extreme G-2.exe");
            textureSweepExecutable = FindTextureSweepExecutable(this.gameDirectory);
            launcherSettings = LauncherSettings.Load();
            gameSettings = GameSettings.Load(this.gameDirectory);
            launcherSettings.ApplyResolution(gameSettings);
            packStatus = PackStatus.Inspect(launcherSettings.PackRoot);

            Text = "OpenXG2 Launcher";
            ClientSize = new Size(760, 482);
            MinimumSize = new Size(776, 521);
            MaximumSize = new Size(776, 521);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            BackColor = WindowColor;
            ForeColor = MainTextColor;
            Font = new Font("Segoe UI", 9.0f, FontStyle.Regular, GraphicsUnit.Point);
            AutoScaleMode = AutoScaleMode.Dpi;

            if (File.Exists(gameExecutable))
            {
                try
                {
                    Icon gameIcon = Icon.ExtractAssociatedIcon(gameExecutable);
                    if (gameIcon != null)
                    {
                        Icon = (Icon)gameIcon.Clone();
                        gameIcon.Dispose();
                    }
                }
                catch
                {
                }
            }

            Panel header = new Panel();
            header.Dock = DockStyle.Top;
            header.Height = 78;
            header.BackColor = HeaderColor;
            Controls.Add(header);

            Label title = new Label();
            title.Text = "OpenXG2";
            title.Font = new Font("Segoe UI Semibold", 20.0f, FontStyle.Bold, GraphicsUnit.Point);
            title.ForeColor = MainTextColor;
            title.AutoSize = true;
            title.Location = new Point(26, 14);
            header.Controls.Add(title);

            Label subtitle = new Label();
            subtitle.Text = "PC compatibility launcher";
            subtitle.ForeColor = MutedTextColor;
            subtitle.AutoSize = true;
            subtitle.Location = new Point(29, 50);
            header.Controls.Add(subtitle);

            Label readyBadge = new Label();
            readyBadge.Text = File.Exists(gameExecutable) ? "GAME READY" : "GAME NOT FOUND";
            readyBadge.Font = new Font("Segoe UI Semibold", 8.0f, FontStyle.Bold);
            readyBadge.ForeColor = File.Exists(gameExecutable) ? GoodColor : WarningColor;
            readyBadge.TextAlign = ContentAlignment.MiddleRight;
            readyBadge.Size = new Size(180, 24);
            readyBadge.Location = new Point(550, 27);
            header.Controls.Add(readyBadge);

            Panel content = new Panel();
            content.Dock = DockStyle.Fill;
            content.BackColor = WindowColor;
            Controls.Add(content);
            content.BringToFront();

            Label textureCaption = new Label();
            textureCaption.Text = "TEXTURE MODE";
            textureCaption.Font = new Font("Segoe UI Semibold", 9.0f, FontStyle.Bold);
            textureCaption.ForeColor = MutedTextColor;
            textureCaption.AutoSize = true;
            textureCaption.Location = new Point(28, 20);
            content.Controls.Add(textureCaption);

            originalModeButton = CreateModeButton("Original Textures", new Point(28, 48));
            originalModeButton.CheckedChanged += ModeChanged;
            content.Controls.Add(originalModeButton);

            hdModeButton = CreateModeButton("HD Textures", new Point(386, 48));
            hdModeButton.CheckedChanged += ModeChanged;
            hdModeButton.Enabled = packStatus.Ready;
            content.Controls.Add(hdModeButton);

            packStatusLabel = new Label();
            packStatusLabel.AutoSize = false;
            packStatusLabel.Size = new Size(704, 24);
            packStatusLabel.Location = new Point(28, 118);
            packStatusLabel.ForeColor = MutedTextColor;
            content.Controls.Add(packStatusLabel);

            Panel separator = new Panel();
            separator.BackColor = Color.FromArgb(47, 55, 68);
            separator.Size = new Size(704, 1);
            separator.Location = new Point(28, 151);
            content.Controls.Add(separator);

            Label configurationCaption = new Label();
            configurationCaption.Text = "GAME CONFIGURATION";
            configurationCaption.Font = new Font("Segoe UI Semibold", 9.0f, FontStyle.Bold);
            configurationCaption.ForeColor = MutedTextColor;
            configurationCaption.AutoSize = true;
            configurationCaption.Location = new Point(28, 173);
            content.Controls.Add(configurationCaption);

            Label viewDistanceLabel = new Label();
            viewDistanceLabel.Text = "View distance";
            viewDistanceLabel.ForeColor = MutedTextColor;
            viewDistanceLabel.AutoSize = false;
            viewDistanceLabel.Size = new Size(100, 26);
            viewDistanceLabel.Location = new Point(28, 203);
            content.Controls.Add(viewDistanceLabel);

            viewDistanceBox = new ComboBox();
            viewDistanceBox.DropDownStyle = ComboBoxStyle.DropDownList;
            viewDistanceBox.FlatStyle = FlatStyle.Flat;
            viewDistanceBox.BackColor = SurfaceColor;
            viewDistanceBox.ForeColor = MainTextColor;
            viewDistanceBox.Size = new Size(220, 26);
            viewDistanceBox.Location = new Point(140, 199);
            viewDistanceBox.Items.AddRange(new object[]
            {
                "Original (1x)",
                "Extended (2x)",
                "Maximum (3x)"
            });
            viewDistanceBox.SelectedIndex = (int)launcherSettings.ViewDistance;
            viewDistanceBox.SelectedIndexChanged += ViewDistanceChanged;
            content.Controls.Add(viewDistanceBox);

            Label frameRateLabel = new Label();
            frameRateLabel.Text = "Frame rate";
            frameRateLabel.ForeColor = MutedTextColor;
            frameRateLabel.AutoSize = false;
            frameRateLabel.Size = new Size(100, 26);
            frameRateLabel.Location = new Point(386, 203);
            content.Controls.Add(frameRateLabel);

            frameRateBox = new ComboBox();
            frameRateBox.DropDownStyle = ComboBoxStyle.DropDownList;
            frameRateBox.FlatStyle = FlatStyle.Flat;
            frameRateBox.BackColor = SurfaceColor;
            frameRateBox.ForeColor = MainTextColor;
            frameRateBox.Size = new Size(220, 26);
            frameRateBox.Location = new Point(498, 199);
            frameRateBox.Items.AddRange(new object[]
            {
                "30 FPS (original)",
                "60 FPS (smooth)",
                "120 FPS (experimental)"
            });
            frameRateBox.SelectedIndex = launcherSettings.TargetFps == 30
                ? 0
                : launcherSettings.TargetFps == 120 ? 2 : 1;
            content.Controls.Add(frameRateBox);

            Label resolutionLabel = new Label();
            resolutionLabel.Text = "Resolution";
            resolutionLabel.ForeColor = MutedTextColor;
            resolutionLabel.AutoSize = false;
            resolutionLabel.Size = new Size(100, 26);
            resolutionLabel.Location = new Point(28, 243);
            content.Controls.Add(resolutionLabel);

            resolutionBox = new ComboBox();
            resolutionBox.DropDownStyle = ComboBoxStyle.DropDownList;
            resolutionBox.FlatStyle = FlatStyle.Flat;
            resolutionBox.BackColor = SurfaceColor;
            resolutionBox.ForeColor = MainTextColor;
            resolutionBox.Size = new Size(220, 26);
            resolutionBox.Location = new Point(140, 239);
            PopulateResolutionOptions();
            resolutionBox.SelectedIndexChanged += ResolutionChanged;
            content.Controls.Add(resolutionBox);

            Label controllerLabel = new Label();
            controllerLabel.Text = "Controller";
            controllerLabel.ForeColor = MutedTextColor;
            controllerLabel.AutoSize = false;
            controllerLabel.Size = new Size(100, 26);
            controllerLabel.Location = new Point(386, 243);
            content.Controls.Add(controllerLabel);

            Button controllerButton = CreateSecondaryButton(
                "Configure Controls...",
                498,
                239,
                220);
            controllerButton.Click += OpenControllerConfig;
            content.Controls.Add(controllerButton);

            AddInfoRow(content, "Executable", gameExecutable, 267);

            selectedModeLabel = new Label();
            selectedModeLabel.AutoSize = false;
            selectedModeLabel.Size = new Size(704, 22);
            selectedModeLabel.Location = new Point(28, 303);
            selectedModeLabel.ForeColor = MutedTextColor;
            content.Controls.Add(selectedModeLabel);

            Panel footer = new Panel();
            footer.Dock = DockStyle.Bottom;
            footer.Height = 76;
            footer.BackColor = HeaderColor;
            Controls.Add(footer);
            footer.BringToFront();

            Button originalLauncherButton = CreateSecondaryButton("Original Launcher", 26, 18, 134);
            originalLauncherButton.Enabled = File.Exists(originalLauncher);
            originalLauncherButton.Click += OpenOriginalLauncher;
            footer.Controls.Add(originalLauncherButton);

            Button openPackButton = CreateSecondaryButton("Open Pack Folder", 171, 18, 130);
            openPackButton.Click += OpenPackFolder;
            footer.Controls.Add(openPackButton);

            Button automaticSweepButton = CreateSecondaryButton("Automatic Sweep", 313, 18, 160);
            automaticSweepButton.Enabled = File.Exists(textureSweepExecutable);
            automaticSweepButton.Click += RunAutomaticSweep;
            footer.Controls.Add(automaticSweepButton);

            launchButton = new Button();
            launchButton.Text = "Launch Game";
            launchButton.Font = new Font("Segoe UI Semibold", 10.0f, FontStyle.Bold);
            launchButton.ForeColor = Color.FromArgb(7, 24, 29);
            launchButton.BackColor = PrimaryColor;
            launchButton.FlatStyle = FlatStyle.Flat;
            launchButton.FlatAppearance.BorderSize = 0;
            launchButton.FlatAppearance.MouseOverBackColor = PrimaryHoverColor;
            launchButton.Cursor = Cursors.Hand;
            launchButton.Size = new Size(174, 42);
            launchButton.Location = new Point(558, 17);
            launchButton.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            launchButton.Enabled = HasRequiredRuntimeFiles();
            launchButton.Click += LaunchGame;
            footer.Controls.Add(launchButton);
            AcceptButton = launchButton;

            if (launcherSettings.Mode == TextureMode.Hd && packStatus.Ready)
            {
                hdModeButton.Checked = true;
            }
            else
            {
                originalModeButton.Checked = true;
            }
            RefreshModePresentation();
        }

        private RadioButton CreateModeButton(string text, Point location)
        {
            RadioButton button = new ModeRadioButton();
            button.Text = text;
            button.Appearance = Appearance.Button;
            button.TextAlign = ContentAlignment.MiddleCenter;
            button.Font = new Font("Segoe UI Semibold", 11.0f, FontStyle.Bold);
            button.ForeColor = MainTextColor;
            button.BackColor = SurfaceColor;
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderColor = Color.FromArgb(63, 73, 88);
            button.FlatAppearance.BorderSize = 1;
            button.FlatAppearance.MouseOverBackColor = Color.FromArgb(42, 50, 63);
            button.FlatAppearance.CheckedBackColor = SurfaceSelectedColor;
            button.Cursor = Cursors.Hand;
            button.Size = new Size(346, 58);
            button.Location = location;
            return button;
        }

        private Button CreateSecondaryButton(string text, int x, int y, int width)
        {
            Button button = new Button();
            button.Text = text;
            button.ForeColor = MainTextColor;
            button.BackColor = SurfaceColor;
            button.FlatStyle = FlatStyle.Flat;
            button.FlatAppearance.BorderColor = Color.FromArgb(70, 80, 96);
            button.FlatAppearance.BorderSize = 1;
            button.FlatAppearance.MouseOverBackColor = Color.FromArgb(43, 51, 64);
            button.Cursor = Cursors.Hand;
            button.Size = new Size(width, 40);
            button.Location = new Point(x, y);
            return button;
        }

        private void AddInfoRow(Panel parent, string label, string value, int y)
        {
            Label nameLabel = new Label();
            nameLabel.Text = label;
            nameLabel.ForeColor = MutedTextColor;
            nameLabel.AutoSize = false;
            nameLabel.Size = new Size(100, 22);
            nameLabel.Location = new Point(28, y);
            parent.Controls.Add(nameLabel);

            Label valueLabel = new Label();
            valueLabel.Text = value;
            valueLabel.ForeColor = MainTextColor;
            valueLabel.AutoSize = false;
            valueLabel.AutoEllipsis = true;
            valueLabel.Size = new Size(592, 22);
            valueLabel.Location = new Point(140, y);
            ToolTip toolTip = new ToolTip();
            toolTip.SetToolTip(valueLabel, value);
            parent.Controls.Add(valueLabel);
        }

        private void ModeChanged(object sender, EventArgs eventArgs)
        {
            RefreshModePresentation();
        }

        private void ViewDistanceChanged(object sender, EventArgs eventArgs)
        {
            RefreshModePresentation();
        }

        private void ResolutionChanged(object sender, EventArgs eventArgs)
        {
            RefreshModePresentation();
        }

        private void PopulateResolutionOptions()
        {
            int[,] modes = new int[,]
            {
                { 800, 600 },
                { 1024, 768 },
                { 1280, 720 },
                { 1280, 800 },
                { 1280, 960 },
                { 1280, 1024 },
                { 1366, 768 },
                { 1440, 900 },
                { 1600, 900 },
                { 1600, 1200 },
                { 1680, 1050 },
                { 1920, 1080 },
                { 1920, 1200 },
                { 2560, 1440 },
                { 2560, 1600 },
                { 3440, 1440 },
                { 3840, 2160 }
            };
            int desktopWidth = Screen.PrimaryScreen.Bounds.Width;
            int desktopHeight = Screen.PrimaryScreen.Bounds.Height;
            int selectedIndex = -1;
            bool desktopPresent = false;
            bool selectedPresent = false;

            for (int index = 0; index < modes.GetLength(0); ++index)
            {
                ResolutionOption option = new ResolutionOption(modes[index, 0], modes[index, 1]);
                option.IsDesktop = option.Width == desktopWidth && option.Height == desktopHeight;
                desktopPresent = desktopPresent || option.IsDesktop;
                resolutionBox.Items.Add(option);
                if (option.Width == gameSettings.Width && option.Height == gameSettings.Height)
                {
                    selectedIndex = resolutionBox.Items.Count - 1;
                    selectedPresent = true;
                }
            }

            if (!desktopPresent)
            {
                ResolutionOption desktop = new ResolutionOption(desktopWidth, desktopHeight);
                desktop.IsDesktop = true;
                resolutionBox.Items.Add(desktop);
                if (desktop.Width == gameSettings.Width && desktop.Height == gameSettings.Height)
                {
                    selectedIndex = resolutionBox.Items.Count - 1;
                    selectedPresent = true;
                }
            }

            if (!selectedPresent)
            {
                resolutionBox.Items.Add(new ResolutionOption(gameSettings.Width, gameSettings.Height));
                selectedIndex = resolutionBox.Items.Count - 1;
            }
            resolutionBox.SelectedIndex = selectedIndex >= 0 ? selectedIndex : 0;
        }

        private void RefreshModePresentation()
        {
            originalModeButton.BackColor = originalModeButton.Checked
                ? SurfaceSelectedColor
                : SurfaceColor;
            hdModeButton.BackColor = hdModeButton.Checked
                ? SurfaceSelectedColor
                : SurfaceColor;

            if (packStatus.Ready)
            {
                packStatusLabel.Text = string.Format(
                    "HD pack ready: {0:N0} replacement textures",
                    packStatus.ReplacementCount);
                packStatusLabel.ForeColor = GoodColor;
            }
            else if (packStatus.ReplacementCount > 0)
            {
                packStatusLabel.Text = "HD pack needs a verified installation manifest";
                packStatusLabel.ForeColor = WarningColor;
            }
            else
            {
                packStatusLabel.Text = "HD pack not installed";
                packStatusLabel.ForeColor = MutedTextColor;
            }

            string textureSelection = originalModeButton.Checked
                ? "original retail textures"
                : "installed HD replacement pack";
            string controllerSelection = ControllerPreset.Find(
                launcherSettings.ControllerPresetId).DisplayName;
            selectedModeLabel.Text = string.Format(
                "Selected: {0}   |   {1}   |   {2}   |   {3}",
                textureSelection,
                viewDistanceBox.SelectedItem,
                resolutionBox.SelectedItem,
                controllerSelection);
        }

        private bool HasRequiredRuntimeFiles()
        {
            string[] required = new string[]
            {
                "xg2pc.exe",
                "DDraw.dll",
                "dxwrapper.dll",
                "dxwrapper.ini",
                "openxg2_window.dll"
            };
            foreach (string file in required)
            {
                if (!File.Exists(Path.Combine(gameDirectory, file)))
                {
                    return false;
                }
            }
            return true;
        }

        private static string FindTextureSweepExecutable(string gameDirectory)
        {
            string configured = Environment.GetEnvironmentVariable("OPENXG2_TEXTURE_SWEEP_EXE");
            string installed = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs",
                "OpenXG2 Texture Upscale Studio",
                "Texture Asset Sweep.exe");
            string[] candidates = new string[]
            {
                configured,
                Path.Combine(gameDirectory, "Texture Asset Sweep.exe"),
                installed
            };
            foreach (string candidate in candidates)
            {
                if (!string.IsNullOrWhiteSpace(candidate) && File.Exists(candidate))
                {
                    return candidate;
                }
            }
            return installed;
        }

        private void RunAutomaticSweep(object sender, EventArgs eventArgs)
        {
            try
            {
                if (!File.Exists(textureSweepExecutable))
                {
                    throw new FileNotFoundException(
                        "Texture Asset Sweep is not installed. Reinstall Texture Upscale Studio first.",
                        textureSweepExecutable);
                }
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = textureSweepExecutable;
                startInfo.Arguments = "--open-browser";
                startInfo.WorkingDirectory = Path.GetDirectoryName(textureSweepExecutable);
                startInfo.UseShellExecute = true;
                Process.Start(startInfo);
            }
            catch (Exception exception)
            {
                MessageBox.Show(
                    this,
                    exception.Message,
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private void OpenControllerConfig(object sender, EventArgs eventArgs)
        {
            using (ControllerConfigForm form = new ControllerConfigForm(
                gameDirectory,
                launcherSettings))
            {
                if (form.ShowDialog(this) == DialogResult.OK)
                {
                    RefreshModePresentation();
                }
            }
        }

        private void LaunchGame(object sender, EventArgs eventArgs)
        {
            TextureMode mode = hdModeButton.Checked ? TextureMode.Hd : TextureMode.Original;
            packStatus = PackStatus.Inspect(launcherSettings.PackRoot);
            if (mode == TextureMode.Hd && !packStatus.Ready)
            {
                MessageBox.Show(
                    this,
                    "The HD texture pack is not installed or did not pass validation.",
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning);
                hdModeButton.Checked = false;
                originalModeButton.Checked = true;
                return;
            }
            if (!HasRequiredRuntimeFiles())
            {
                MessageBox.Show(
                    this,
                    "The OpenXG2 compatibility files are incomplete. Run the launcher installer again.",
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return;
            }
            if (Process.GetProcessesByName("xg2pc").Length > 0)
            {
                MessageBox.Show(
                    this,
                    "Extreme-G 2 is already running.",
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
                return;
            }

            try
            {
                launcherSettings.Mode = mode;
                launcherSettings.ViewDistance = (ViewDistanceMode)viewDistanceBox.SelectedIndex;
                launcherSettings.TargetFps = frameRateBox.SelectedIndex == 0
                    ? 30
                    : frameRateBox.SelectedIndex == 2 ? 120 : 60;
                gameSettings.TargetFps = launcherSettings.TargetFps;
                ResolutionOption resolution = resolutionBox.SelectedItem as ResolutionOption;
                if (resolution == null)
                {
                    throw new InvalidOperationException("Select a valid display resolution.");
                }
                gameSettings.Width = resolution.Width;
                gameSettings.Height = resolution.Height;
                launcherSettings.ResolutionWidth = resolution.Width;
                launcherSettings.ResolutionHeight = resolution.Height;
                launcherSettings.Save();
                gameSettings.TrySaveResolution(gameDirectory);
                ProcessStartInfo startInfo = LaunchContract.Create(
                    gameDirectory,
                    gameSettings,
                    mode,
                    launcherSettings.ViewDistance,
                    packStatus);
                Hide();
                Process gameProcess = Process.Start(startInfo);
                NativeMethods.FocusProcessWindow(gameProcess);
                if (gameProcess.HasExited)
                {
                    Show();
                    throw new InvalidOperationException(
                        "The game exited during startup with code " + gameProcess.ExitCode + ".");
                }
                Close();
            }
            catch (Exception exception)
            {
                Show();
                MessageBox.Show(
                    this,
                    "The game could not be started.\r\n\r\n" + exception.Message,
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private void OpenOriginalLauncher(object sender, EventArgs eventArgs)
        {
            try
            {
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = originalLauncher;
                startInfo.WorkingDirectory = gameDirectory;
                startInfo.UseShellExecute = true;
                Process.Start(startInfo);
            }
            catch (Exception exception)
            {
                MessageBox.Show(
                    this,
                    exception.Message,
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }

        private void OpenPackFolder(object sender, EventArgs eventArgs)
        {
            try
            {
                Directory.CreateDirectory(packStatus.ReplacementDirectory);
                ProcessStartInfo startInfo = new ProcessStartInfo();
                startInfo.FileName = "explorer.exe";
                startInfo.Arguments = "\"" + packStatus.Root + "\"";
                startInfo.UseShellExecute = true;
                Process.Start(startInfo);
            }
            catch (Exception exception)
            {
                MessageBox.Show(
                    this,
                    exception.Message,
                    "OpenXG2 Launcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
            }
        }
    }

    internal static class Diagnostics
    {
        public static int Run(string gameDirectory, string outputPath)
        {
            StringBuilder report = new StringBuilder();
            bool success = true;
            string normalizedGameDirectory = Path.GetFullPath(gameDirectory);
            GameSettings gameSettings = GameSettings.Load(normalizedGameDirectory);
            LauncherSettings launcherSettings = LauncherSettings.Load();
            launcherSettings.ApplyResolution(gameSettings);
            PackStatus packStatus = PackStatus.Inspect(launcherSettings.PackRoot);
            string[] required = new string[]
            {
                "xg2pc.exe",
                "Play Extreme G-2.exe",
                "DDraw.dll",
                "dxwrapper.dll",
                "dxwrapper.ini",
                "openxg2_window.dll"
            };

            report.AppendLine("OpenXG2 launcher self-test");
            report.AppendLine("Game directory: " + normalizedGameDirectory);
            foreach (string file in required)
            {
                bool present = File.Exists(Path.Combine(normalizedGameDirectory, file));
                report.AppendLine(string.Format("{0}: {1}", file, present ? "PASS" : "MISSING"));
                success = success && present;
            }
            report.AppendLine("Arguments: " + gameSettings.Arguments);
            report.AppendLine(string.Format("Resolution: {0} x {1}", gameSettings.Width, gameSettings.Height));
            report.AppendLine("Target FPS: " + gameSettings.TargetFps);
            report.AppendLine(
                "Frame timing: 60 Hz presentation with paced 60 Hz retail race worker");
            report.AppendLine("Pack root: " + packStatus.Root);
            report.AppendLine("HD manifest: " + (packStatus.ManifestPresent ? "PASS" : "NOT INSTALLED"));
            report.AppendLine("HD replacements: " + packStatus.ReplacementCount);
            report.AppendLine("HD selectable: " + (packStatus.Ready ? "YES" : "NO"));
            report.AppendLine(
                "Controller preset: " +
                ControllerPreset.Find(launcherSettings.ControllerPresetId).DisplayName);
            int controllerPresetCount = 0;
            foreach (ControllerPreset preset in ControllerPreset.GetAll())
            {
                if (preset.Id != ControllerPreset.CurrentId &&
                    File.Exists(preset.ResolvePath(normalizedGameDirectory)))
                {
                    ++controllerPresetCount;
                }
            }
            report.AppendLine("Controller presets found: " + controllerPresetCount + "/4");

            ProcessStartInfo original = LaunchContract.Create(
                normalizedGameDirectory,
                gameSettings,
                TextureMode.Original,
                launcherSettings.ViewDistance,
                packStatus);
            ProcessStartInfo hd = LaunchContract.Create(
                normalizedGameDirectory,
                gameSettings,
                TextureMode.Hd,
                launcherSettings.ViewDistance,
                packStatus);
            report.AppendLine(
                "Original contract: OPENXG2_TEXTURE_PACK=" +
                original.EnvironmentVariables["OPENXG2_TEXTURE_PACK"]);
            report.AppendLine(
                "Steam contract: SteamAppId=" +
                original.EnvironmentVariables["SteamAppId"]);
            report.AppendLine(
                "HD contract: OPENXG2_TEXTURE_PACK=" +
                hd.EnvironmentVariables["OPENXG2_TEXTURE_PACK"]);
            report.AppendLine(
                "HD contract root: " +
                hd.EnvironmentVariables["OPENXG2_TEXTURE_PACK_DIR"]);
            report.AppendLine(
                "View distance contract: draw=" +
                original.EnvironmentVariables["OPENXG2_DRAW_DISTANCE"] +
                ", fog scale=" +
                original.EnvironmentVariables["OPENXG2_FOG_SCALE"]);
            report.AppendLine("Result: " + (success ? "PASS" : "FAIL"));

            string outputDirectory = Path.GetDirectoryName(Path.GetFullPath(outputPath));
            if (!Directory.Exists(outputDirectory))
            {
                Directory.CreateDirectory(outputDirectory);
            }
            File.WriteAllText(outputPath, report.ToString(), Encoding.UTF8);
            return success ? 0 : 2;
        }
    }

    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string gameDirectory = AppDomain.CurrentDomain.BaseDirectory;
            string selfTestOutput = Path.Combine(
                Path.GetTempPath(),
                "openxg2-launcher-self-test.txt");
            bool selfTest = false;
            string requestedResolution = null;

            for (int index = 0; index < args.Length; ++index)
            {
                if (args[index].Equals("--self-test", StringComparison.OrdinalIgnoreCase))
                {
                    selfTest = true;
                }
                else if (args[index].Equals("--game-dir", StringComparison.OrdinalIgnoreCase) &&
                    index + 1 < args.Length)
                {
                    gameDirectory = args[++index];
                }
                else if (args[index].Equals("--self-test-output", StringComparison.OrdinalIgnoreCase) &&
                    index + 1 < args.Length)
                {
                    selfTestOutput = args[++index];
                }
                else if (args[index].Equals("--set-resolution", StringComparison.OrdinalIgnoreCase) &&
                    index + 1 < args.Length)
                {
                    requestedResolution = args[++index];
                }
            }

            if (!string.IsNullOrWhiteSpace(requestedResolution))
            {
                int width;
                int height;
                if (!GameSettings.TryParseResolution(requestedResolution, out width, out height))
                {
                    return 4;
                }

                LauncherSettings settings = LauncherSettings.Load();
                settings.ResolutionWidth = width;
                settings.ResolutionHeight = height;
                settings.Save();

                GameSettings retailSettings = GameSettings.Load(gameDirectory);
                retailSettings.Width = width;
                retailSettings.Height = height;
                retailSettings.TrySaveResolution(gameDirectory);

                if (!selfTest)
                {
                    return 0;
                }
            }

            if (selfTest)
            {
                try
                {
                    return Diagnostics.Run(gameDirectory, selfTestOutput);
                }
                catch (Exception exception)
                {
                    File.WriteAllText(
                        selfTestOutput,
                        "OpenXG2 launcher self-test\r\nResult: FAIL\r\n" + exception,
                        Encoding.UTF8);
                    return 3;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new LauncherForm(gameDirectory));
            return 0;
        }
    }
}
