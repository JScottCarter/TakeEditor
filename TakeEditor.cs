// Take Editor: the editor as a window. Pick a take from the list, tick what you want, press the button.
// It runs the same programs as the .bat files (make_edit.py, agent_edit.py, review_window.ps1, export_timeline.py)
// and says what is happening in plain words. Nothing here needs a file dragged or a command typed.
// C# 5 only (compiled in memory by Windows PowerShell's Add-Type from TakeEditor.ps1; there is no .exe).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace TakeEditorApp
{
    public static class App
    {
        // test: "" for a person; for a check without a person, key=value;key=value (take, mode, wide, tall, look, deep,
        // answer, shot, go). It picks, clicks and saves pictures of the window, then closes.
        [STAThread]
        public static void Run(string here, string test)
        {
            var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
            var w = new EditorWindow(here, test ?? "");
            app.Run(w);
        }
    }

    public class EditorWindow : Window
    {
        static SolidColorBrush B(byte r, byte g, byte b) { var x = new SolidColorBrush(Color.FromRgb(r, g, b)); x.Freeze(); return x; }
        static readonly Brush Back = B(0x10, 0x14, 0x16), Ink = B(0xE8, 0xEC, 0xEC), Dim = B(0x8A, 0x96, 0x98), Coral = B(0xFF, 0x80, 0x66),
            Panel = B(0x1C, 0x23, 0x26), Green = B(0x7B, 0xD3, 0x8A), Gold = B(0xF4, 0xD6, 0x6F);

        readonly string here, python, deepFilter, stateFile; readonly Dictionary<string, string> test = new Dictionary<string, string>();
        readonly Dictionary<string, string> state = new Dictionary<string, string>();
        ComboBox takeBox, lookBox; RadioButton modeMake, modeFix, modeAi; CheckBox wideBox, tallBox, deepBox, pausesBox;
        TextBlock status, takeNote; ProgressBar bar; TextBox log; WrapPanel results;
        Button makeBtn, stopBtn, wideBtn, tallBtn, folderBtn, checkBtn, fixedBtn, reviewBtn, exportBtn;
        Process proc, reviewProc; readonly StringBuilder output = new StringBuilder(); readonly List<string> aiLines = new List<string>();
        string take, resultDir, lastStep = "", stepText = "", runMode = ""; int stepN, stepCount; bool finished, stopped; DateTime began;
        System.Windows.Threading.DispatcherTimer clock;

        public EditorWindow(string here, string testSpec)
        {
            this.here = here;
            foreach (var kv in testSpec.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries)) { int i = kv.IndexOf('='); if (i > 0) test[kv.Substring(0, i).Trim()] = kv.Substring(i + 1).Trim(); }
            python = FindPython(); deepFilter = FindDeepFilter();
            string lad = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TakeEditor");
            try { Directory.CreateDirectory(lad); } catch { }
            stateFile = System.IO.Path.Combine(lad, "window.txt"); LoadState();

            Title = "Take Editor"; Width = 860; Height = 820; MinWidth = 620; MinHeight = 520; Background = Back;
            WindowStartupLocation = WindowStartupLocation.CenterScreen; FontFamily = new FontFamily("Segoe UI");
            var area = SystemParameters.WorkArea; if (Height > area.Height - 20) Height = area.Height - 20;
            var root = new StackPanel { Margin = new Thickness(24, 18, 24, 18) };
            root.Children.Add(new TextBlock { Text = "Take Editor", Foreground = Ink, FontSize = 24, FontWeight = FontWeights.Bold });
            root.Children.Add(new TextBlock { Foreground = Dim, FontSize = 14, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 4, 0, 16),
                Text = "Pick a take. I cut off the start and the end, follow your face with wide and close shots, apply your look, master the sound and add captions." });

            // ---- the take
            root.Children.Add(Label("Take"));
            var trow = new DockPanel { Margin = new Thickness(0, 0, 0, 4) };
            var browse = Btn("Choose a file...", false, Browse); browse.Margin = new Thickness(8, 0, 0, 0); DockPanel.SetDock(browse, Dock.Right); trow.Children.Add(browse);
            takeBox = new ComboBox { FontSize = 14 }; trow.Children.Add(takeBox);
            root.Children.Add(trow);
            takeNote = new TextBlock { Foreground = Dim, FontSize = 12.5, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 14) };
            root.Children.Add(takeNote);

            // ---- what to do
            root.Children.Add(Label("What to do"));
            modeMake = Radio("Make the video", "The quickest. Cuts, look, sound, captions and a quality check.");
            modeFix = Radio("Make it, then fix what this PC can fix by itself", "Long pauses, shots that are too short, cameras that differ in brightness, lip sync. Builds it again after each fix and keeps the better one. No AI. Takes longer.");
            modeAi = Radio("Make it, fix it, then have my AI review it", "As above, then your own AI reads the captions and the measurements and asks for fixes. It asks you before anything is sent, and before any word is changed.");
            string m = Get("mode", "make"); (m == "ai" ? modeAi : m == "fix" ? modeFix : modeMake).IsChecked = true;

            // ---- options
            var cols = new Grid { Margin = new Thickness(0, 12, 0, 0) };
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) }); cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            var left = new StackPanel { Margin = new Thickness(0, 0, 14, 0) }; var right = new StackPanel(); Grid.SetColumn(right, 1); cols.Children.Add(left); cols.Children.Add(right);
            left.Children.Add(Label("Make"));
            wideBox = Check("Wide, for YouTube  (16:9, subtitles in a file)", Get("wide", "1") == "1");
            tallBox = Check("Tall, for Shorts, Reels and TikTok  (9:16, captions on the picture)", Get("tall", "1") == "1");
            left.Children.Add(wideBox); left.Children.Add(tallBox);
            left.Children.Add(new TextBlock { Height = 10 });
            left.Children.Add(Label("Look"));
            lookBox = new ComboBox { FontSize = 14 }; FillLooks(); left.Children.Add(lookBox);
            right.Children.Add(Label("Sound"));
            deepBox = Check("Noisy room: take the room noise out of the voice", Get("deep", "0") == "1" && deepFilter != null);
            deepBox.IsEnabled = deepFilter != null;
            right.Children.Add(deepBox);
            right.Children.Add(new TextBlock { Foreground = Dim, FontSize = 12.5, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(24, 0, 0, 8),
                Text = deepFilter != null ? "For a fan, a heater or traffic. It does not take echo out of a bare room."
                                          : "Not available: deep-filter.exe is not in the TakeEditor_tools\\deepfilter folder." });
            pausesBox = Check("Leave every pause as I recorded it", Get("pauses", "0") == "1");
            right.Children.Add(pausesBox);
            root.Children.Add(modeMake); root.Children.Add(modeFix); root.Children.Add(modeAi);
            root.Children.Add(cols);

            // ---- go, progress, results
            status = new TextBlock { Foreground = Dim, FontSize = 15, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 18, 0, 6) };
            bar = new ProgressBar { Height = 8, Minimum = 0, Maximum = 5, Visibility = Visibility.Collapsed, Foreground = Coral, Background = Panel, BorderThickness = new Thickness(0) };
            root.Children.Add(status); root.Children.Add(bar);
            var go = new WrapPanel { Margin = new Thickness(0, 10, 0, 0) };
            makeBtn = Btn("Make the video", true, Make); stopBtn = Btn("Stop", false, Stop); stopBtn.Visibility = Visibility.Collapsed;
            go.Children.Add(makeBtn); go.Children.Add(stopBtn); root.Children.Add(go);
            results = new WrapPanel { Margin = new Thickness(0, 6, 0, 0) };
            wideBtn = Btn("▶  Watch the wide one", true, () => Watch("_16x9")); tallBtn = Btn("▶  Watch the tall one", true, () => Watch("_9x16"));
            folderBtn = Btn("Open its folder", false, OpenFolder);
            checkBtn = Btn("What the check found", false, () => OpenText(Out("_16x9", "_QA.txt"), Out("_9x16", "_QA.txt")));
            fixedBtn = Btn("What was fixed", false, OpenFixed);
            reviewBtn = Btn("Review this edit with my AI", false, ReviewEdit);
            reviewBtn.ToolTip = "Your own AI reads the measurements of this edit and lists what to fix. Its window asks before anything is sent.";
            exportBtn = Btn("Send it to another editor", false, Export);
            exportBtn.ToolTip = "Writes the cut as a timeline for DaVinci Resolve, Premiere, Final Cut, Kdenlive or Shotcut, with the sound as WAV files.";
            foreach (var b in new[] { wideBtn, tallBtn, folderBtn, checkBtn, fixedBtn, reviewBtn, exportBtn }) results.Children.Add(b);
            root.Children.Add(results);
            log = new TextBox { IsReadOnly = true, Background = Panel, Foreground = Dim, BorderThickness = new Thickness(0), FontFamily = new FontFamily("Consolas"), FontSize = 12,
                Height = 150, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Auto, TextWrapping = TextWrapping.NoWrap,
                Margin = new Thickness(0, 10, 0, 0), Visibility = Visibility.Collapsed };
            root.Children.Add(log);
            Content = new ScrollViewer { Content = root, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };

            FillTakes(test.ContainsKey("take") ? test["take"] : Get("take", ""));
            takeBox.SelectionChanged += (s, e) => ShowExisting();
            foreach (var r in new[] { modeMake, modeFix, modeAi }) r.Checked += (s, e) => ShowExisting();
            Closing += (s, e) =>
            {
                if (Running() && test.Count == 0)
                {
                    if (MessageBox.Show(this, "The video is still being made. Stop it?", "Take Editor", MessageBoxButton.YesNo) != MessageBoxResult.Yes) { e.Cancel = true; return; }
                    KillTree();
                }
                SaveState();
            };
            ShowExisting();
            if (python == null) { status.Foreground = Coral; status.Text = "Python was not found. It should be in Blender\\tts\\.venv beside the TakeEditor folder."; makeBtn.IsEnabled = false; }
            if (test.Count > 0) Loaded += (s, e) => Dispatcher.BeginInvoke((Action)RunTest, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
        }

        // ------------------------------------------------------------------ small parts
        TextBlock Label(string t) { return new TextBlock { Text = t.ToUpperInvariant(), Foreground = Dim, FontSize = 12.5, Margin = new Thickness(0, 0, 0, 4) }; }
        CheckBox Check(string t, bool on) { return new CheckBox { IsChecked = on, Margin = new Thickness(0, 3, 0, 3), Cursor = Cursors.Hand, Content = new TextBlock { Text = t, Foreground = Ink, FontSize = 14, TextWrapping = TextWrapping.Wrap } }; }
        RadioButton Radio(string t, string about)
        {
            var sp = new StackPanel();
            sp.Children.Add(new TextBlock { Text = t, Foreground = Ink, FontSize = 14.5, FontWeight = FontWeights.SemiBold });
            sp.Children.Add(new TextBlock { Text = about, Foreground = Dim, FontSize = 12.5, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 1, 0, 0) });
            return new RadioButton { GroupName = "mode", Content = sp, Margin = new Thickness(0, 4, 0, 4), Cursor = Cursors.Hand, VerticalContentAlignment = VerticalAlignment.Top };
        }
        Button Btn(string text, bool primary, Action click)
        {
            var b = new Button { Content = text, FontSize = 14, Padding = new Thickness(14, 6, 14, 6), Margin = new Thickness(0, 0, 8, 6), Cursor = Cursors.Hand,
                Background = primary ? Coral : Panel, Foreground = primary ? Back : Ink, BorderThickness = new Thickness(0), FontWeight = primary ? FontWeights.SemiBold : FontWeights.Normal };
            b.Click += (s, e) => click();
            return b;
        }
        static string Q(string s) { return "\"" + s.TrimEnd('\\') + "\""; }
        bool Running() { return proc != null && !proc.HasExited; }

        string FindPython()
        {
            foreach (string c in new[] { Environment.GetEnvironmentVariable("TAKEEDITOR_PYTHON") ?? "", System.IO.Path.Combine(here, "..", "Blender", "tts", ".venv", "Scripts", "python.exe"),
                                         System.IO.Path.Combine(here, "tts", ".venv", "Scripts", "python.exe") })
                try { if (c.Length > 0 && File.Exists(c)) return System.IO.Path.GetFullPath(c); } catch { }
            return null;
        }
        string FindDeepFilter()
        {
            try
            {
                string env = (Environment.GetEnvironmentVariable("TAKEEDITOR_DEEPFILTER") ?? "").Trim('"', ' ');
                if (env.Length > 0 && File.Exists(env)) return env;
                string d = System.IO.Path.Combine(here, "..", "TakeEditor_tools", "deepfilter");
                if (Directory.Exists(d)) return Directory.GetFiles(d, "deep-filter*.exe").FirstOrDefault();
            }
            catch { }
            return null;
        }

        // ------------------------------------------------------------------ what the window remembers
        string Get(string k, string d) { string v; if (test.TryGetValue(k, out v)) return v; return state.TryGetValue(k, out v) ? v : d; }
        void LoadState()
        {
            try { foreach (var l in File.ReadAllLines(stateFile, Encoding.UTF8)) { int i = l.IndexOf('='); if (i > 0) state[l.Substring(0, i)] = l.Substring(i + 1); } } catch { }
        }
        void SaveState()
        {
            if (test.Count > 0) return;
            try
            {
                state["mode"] = modeAi.IsChecked == true ? "ai" : modeFix.IsChecked == true ? "fix" : "make";
                state["wide"] = wideBox.IsChecked == true ? "1" : "0"; state["tall"] = tallBox.IsChecked == true ? "1" : "0";
                state["deep"] = deepBox.IsChecked == true ? "1" : "0"; state["pauses"] = pausesBox.IsChecked == true ? "1" : "0";
                state["look"] = LookKey(); state["take"] = Take() ?? "";
                File.WriteAllLines(stateFile, state.Select(kv => kv.Key + "=" + kv.Value).ToArray(), Encoding.UTF8);
            }
            catch { }
        }

        // ------------------------------------------------------------------ takes and looks
        static string TakesRoot() { return System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Teleprompter"); }
        void FillTakes(string select)
        {
            takeBox.Items.Clear();
            var files = new List<FileInfo>(); var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            Action<string> addDir = d => { try { if (Directory.Exists(d)) foreach (var f in new DirectoryInfo(d).GetFiles("*_take_*.mp4")) if (!f.Name.Contains("_BAD.") && seen.Add(f.FullName)) files.Add(f); } catch { } };
            string root = TakesRoot();
            addDir(System.IO.Path.Combine(root, "takes"));
            try { if (Directory.Exists(root)) foreach (var d in Directory.GetDirectories(root)) if (!System.IO.Path.GetFileName(d).StartsWith("_")) addDir(System.IO.Path.Combine(d, "takes")); } catch { }
            foreach (string r in Get("chosen", "").Split(new[] { '|' }, StringSplitOptions.RemoveEmptyEntries)) try { if (File.Exists(r) && seen.Add(r)) files.Add(new FileInfo(r)); } catch { }
            if (!string.IsNullOrEmpty(select)) try { if (File.Exists(select) && seen.Add(select)) files.Add(new FileInfo(select)); } catch { }
            foreach (var f in files.OrderByDescending(f => f.LastWriteTime))
            {
                string project = f.Directory != null && f.Directory.Parent != null ? f.Directory.Parent.Name : "";
                var it = new ComboBoxItem { Content = f.Name + "      " + f.LastWriteTime.ToString("ddd d MMM HH:mm") + "   " + (f.Length / 1048576) + " MB" + (project.Length > 0 ? "      in " + project : ""), Tag = f.FullName };
                takeBox.Items.Add(it);
                if (!string.IsNullOrEmpty(select) && string.Equals(f.FullName, select, StringComparison.OrdinalIgnoreCase)) takeBox.SelectedItem = it;
            }
            if (takeBox.SelectedItem == null && takeBox.Items.Count > 0) takeBox.SelectedIndex = 0;
        }
        void Browse()
        {
            if (Running()) return;
            var dlg = new Microsoft.Win32.OpenFileDialog { Filter = "Video takes|*.mp4;*.mov;*.mkv|All files|*.*", Title = "Choose a take" };
            string cur = Take(); try { dlg.InitialDirectory = cur != null ? System.IO.Path.GetDirectoryName(cur) : TakesRoot(); } catch { }
            if (dlg.ShowDialog(this) != true) return;
            var chosen = Get("chosen", "").Split(new[] { '|' }, StringSplitOptions.RemoveEmptyEntries).ToList();
            chosen.RemoveAll(c => string.Equals(c, dlg.FileName, StringComparison.OrdinalIgnoreCase)); chosen.Insert(0, dlg.FileName);
            state["chosen"] = string.Join("|", chosen.Take(12).ToArray());
            FillTakes(dlg.FileName); ShowExisting();
        }
        void FillLooks()
        {
            string dir = System.IO.Path.Combine(here, "looks"), active = "evening";
            try { string a = File.ReadAllText(System.IO.Path.Combine(dir, "_active.txt")).Trim(); if (a.Length > 0) active = a; } catch { }
            lookBox.Items.Add(new ComboBoxItem { Content = "My look  (\"" + active + "\", the one picked in the Look window)", Tag = "" });
            try { foreach (var f in Directory.GetFiles(dir, "*.json").OrderBy(x => x)) { string n = System.IO.Path.GetFileNameWithoutExtension(f); lookBox.Items.Add(new ComboBoxItem { Content = n, Tag = n }); } } catch { }
            lookBox.Items.Add(new ComboBoxItem { Content = "No look  (as the camera recorded it; much quicker)", Tag = "-" });
            string want = Get("look", "");
            foreach (ComboBoxItem it in lookBox.Items) if ((string)it.Tag == want) lookBox.SelectedItem = it;
            if (lookBox.SelectedItem == null) lookBox.SelectedIndex = 0;
        }
        string LookKey() { var it = lookBox.SelectedItem as ComboBoxItem; return it == null ? "" : (string)it.Tag; }
        string Take() { var it = takeBox.SelectedItem as ComboBoxItem; return it == null ? null : (string)it.Tag; }
        string Base() { return take == null ? "" : System.IO.Path.GetFileNameWithoutExtension(take); }
        string Project() { return take == null ? "" : System.IO.Path.GetDirectoryName(System.IO.Path.GetDirectoryName(take)); }
        string Out(string shape, string ext = ".mp4") { return take == null || resultDir == null ? "" : System.IO.Path.Combine(resultDir, Base() + shape + ext); }

        // The newest finished edit of this take: <project>\edit, or a round the fix loop kept (<project>\edit_auto_r1 ...).
        string FindResult()
        {
            try
            {
                string p = Project(), b = Base(); DateTime best = DateTime.MinValue; string dir = null;
                foreach (string d in Directory.GetDirectories(p, "edit*"))
                {
                    if (d.EndsWith("_dropped", StringComparison.OrdinalIgnoreCase)) continue;
                    foreach (string shape in new[] { "_16x9", "_9x16" })
                    {
                        string f = System.IO.Path.Combine(d, b + shape + ".mp4");
                        if (File.Exists(f) && File.GetLastWriteTime(f) > best) { best = File.GetLastWriteTime(f); dir = d; }
                    }
                }
                return dir;
            }
            catch { return null; }
        }

        void ShowExisting()
        {
            if (Running()) return;
            take = Take();
            if (take == null)
            {
                takeNote.Text = "No video takes were found in " + TakesRoot() + ". Record one with the Teleprompter in video mode, or press \"Choose a file...\".";
                makeBtn.IsEnabled = false; ShowResults(false); return;
            }
            makeBtn.IsEnabled = python != null;
            takeNote.Text = take;
            resultDir = FindResult();
            bool has = resultDir != null;
            ShowResults(has);
            makeBtn.Content = has ? "Make it again" : "Make the video";
            status.Foreground = Dim;
            status.Text = has ? "This take already has a video (in " + System.IO.Path.GetFileName(resultDir) + "). Watch it, or make it again."
                              : "Allow about three minutes for each minute of the take the first time. Most of that is the look; you can leave it running.";
        }

        void ShowResults(bool on)
        {
            bool w = on && File.Exists(Out("_16x9")), t = on && File.Exists(Out("_9x16"));
            wideBtn.Visibility = w ? Visibility.Visible : Visibility.Collapsed; tallBtn.Visibility = t ? Visibility.Visible : Visibility.Collapsed;
            folderBtn.Visibility = w || t ? Visibility.Visible : Visibility.Collapsed;
            checkBtn.Visibility = on && (File.Exists(Out("_16x9", "_QA.txt")) || File.Exists(Out("_9x16", "_QA.txt"))) ? Visibility.Visible : Visibility.Collapsed;
            fixedBtn.Visibility = on && FixedFile() != null ? Visibility.Visible : Visibility.Collapsed;
            reviewBtn.Visibility = w && File.Exists(System.IO.Path.Combine(here, "review_window.ps1")) ? Visibility.Visible : Visibility.Collapsed;
            exportBtn.Visibility = w || t ? Visibility.Visible : Visibility.Collapsed;
        }

        // ------------------------------------------------------------------ the result buttons
        void Watch(string shape)
        {
            string f = Out(shape);
            try { if (File.Exists(f)) Process.Start(new ProcessStartInfo(f) { UseShellExecute = true }); }
            catch (Exception ex) { status.Foreground = Coral; status.Text = "Could not open the video: " + ex.Message; }
        }
        void OpenFolder()
        {
            string f = Out("_16x9"); if (!File.Exists(f)) f = Out("_9x16");
            if (File.Exists(f)) Process.Start("explorer.exe", "/select,\"" + f + "\"");
        }
        void OpenText(params string[] files)
        {
            foreach (string f in files) if (File.Exists(f)) { Process.Start("notepad.exe", "\"" + f + "\""); return; }
        }
        // the fix loop's notes: <project>\WATCH\<version> REVIEW - <take>.txt
        string FixedFile()
        {
            try
            {
                if (resultDir == null) return null;
                string ver = System.IO.Path.GetFileName(resultDir); ver = ver.StartsWith("edit_") ? ver.Substring(5) : ver;
                string f = System.IO.Path.Combine(Project(), "WATCH", ver + " REVIEW - " + Base() + ".txt");
                return File.Exists(f) ? f : null;
            }
            catch { return null; }
        }
        void OpenFixed() { string f = FixedFile(); if (f != null) OpenText(f); }

        void ReviewEdit()
        {
            if (reviewProc != null && !reviewProc.HasExited)
            { status.Foreground = Gold; status.Text = "The review window is already open. If you cannot see it, look for \"Review this edit\" on the taskbar."; return; }
            string ps1 = System.IO.Path.Combine(here, "review_window.ps1");
            if (resultDir == null || !File.Exists(ps1)) return;
            try
            {
                reviewProc = new Process { EnableRaisingEvents = true, StartInfo = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File " + Q(ps1) + " " + Q(resultDir) + " -Take " + Q(Base())) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = here } };
                reviewProc.Exited += (s, e) => Dispatcher.BeginInvoke((Action)(() =>
                {
                    reviewBtn.IsEnabled = true; reviewBtn.Content = "Review this edit with my AI";
                    if (status.Text.StartsWith("The review window")) { status.Foreground = Dim; status.Text = "The review window was closed. Its notes, if it made any, are in the review folder inside the edit folder."; }
                }));
                reviewProc.Start();
                reviewBtn.IsEnabled = false; reviewBtn.Content = "Review window is open";
                status.Foreground = Gold; status.Text = "The review window is opening (a few seconds). It asks before anything is sent.";
            }
            catch (Exception ex) { status.Foreground = Coral; status.Text = "Could not start the review: " + ex.Message; }
        }

        void Export()
        {
            if (resultDir == null || python == null) return;
            string shape = File.Exists(Out("_16x9")) ? "16x9" : "9x16", dir = resultDir, b = Base();
            exportBtn.IsEnabled = false; status.Foreground = Gold; status.Text = "Writing the timeline and the sound files...";
            var psi = new ProcessStartInfo(python, "-u " + Q(System.IO.Path.Combine(here, "export_timeline.py")) + " " + Q(dir) + " --take " + Q(b) + " --shape " + shape)
                { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = here, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            var sb = new StringBuilder();
            try
            {
                var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
                p.OutputDataReceived += (s, e) => { if (e.Data != null) lock (sb) sb.AppendLine(e.Data); };
                p.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (sb) sb.AppendLine(e.Data); };
                p.Exited += (s, e) => Dispatcher.BeginInvoke((Action)(() =>
                {
                    exportBtn.IsEnabled = true; string hand = System.IO.Path.Combine(dir, "handoff"); string all; lock (sb) all = sb.ToString().Trim();
                    var m = Regex.Match(all, @"EXPORT (\d+) shots");
                    if (m.Success && Directory.Exists(hand))
                    {
                        status.Foreground = Green; status.Text = "Written: " + m.Groups[1].Value + " shots, in the handoff folder (it is open now). In the other editor use File > Import > Timeline and pick the .xml file.";
                        if (test.Count == 0) Process.Start("explorer.exe", "\"" + hand + "\"");
                    }
                    else { status.Foreground = Coral; var last = all.Split('\n').Select(x => x.Trim()).LastOrDefault(x => x.Length > 0) ?? "no reason given"; status.Text = "The timeline was not written. " + last; }
                    log.Visibility = Visibility.Visible; log.Text = all;
                    if (test.ContainsKey("export")) TestEnd("export");
                }));
                p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine();
            }
            catch (Exception ex) { exportBtn.IsEnabled = true; status.Foreground = Coral; status.Text = "Could not start: " + ex.Message; }
        }

        // ------------------------------------------------------------------ making the video
        void KillTree()
        {
            try { var k = Process.Start(new ProcessStartInfo("taskkill", "/PID " + proc.Id + " /T /F") { UseShellExecute = false, CreateNoWindow = true }); if (k != null) k.WaitForExit(4000); } catch { }
        }
        void Stop()
        {
            if (!Running()) return;
            if (MessageBox.Show(this, "Stop making this video? What is finished so far is kept, so making it again is quicker.", "Take Editor", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
            stopped = true; KillTree();
        }

        void Make()
        {
            if (Running()) return;
            take = Take(); if (take == null || python == null) return;
            var shapes = new List<string>(); if (wideBox.IsChecked == true) shapes.Add("16x9"); if (tallBox.IsChecked == true) shapes.Add("9x16");
            if (shapes.Count == 0) { status.Text = "Tick wide, tall or both first."; status.Foreground = Coral; return; }
            runMode = modeAi.IsChecked == true ? "ai" : modeFix.IsChecked == true ? "fix" : "make";
            if (runMode != "make" && !shapes.Contains("16x9")) { status.Text = "The fixing and the review work on the wide video: tick Wide as well."; status.Foreground = Coral; return; }
            string look = LookKey();
            string extra = (look == "-" ? " --no-grade" : look.Length > 0 ? " --look " + Q(look) : "") + (deepBox.IsChecked == true ? " --deep-clean" : "") + (pausesBox.IsChecked == true ? " --no-tighten" : "");
            string args;
            if (runMode == "make") args = "-u " + Q(System.IO.Path.Combine(here, "make_edit.py")) + " " + Q(take) + " --shapes " + string.Join(",", shapes) + extra;
            else args = "-u " + Q(System.IO.Path.Combine(here, "agent_edit.py")) + " " + Q(take) + " --shapes " + string.Join(",", shapes)
                      + (runMode == "ai" ? " --ai-default claude_code --ask" : " --ai off") + (test.ContainsKey("extra") ? " " + test["extra"] : "") + (extra.Length > 0 ? " --" + extra : "");
            var psi = new ProcessStartInfo(python, args)
                { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true, WorkingDirectory = here,
                  StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"; psi.EnvironmentVariables["TAKEEDITOR_WINDOW"] = "1";
            output.Clear(); aiLines.Clear(); log.Text = ""; log.Visibility = Visibility.Visible; finished = false; stopped = false; lastStep = ""; stepN = 0;
            stepCount = 1 + (look == "-" ? 0 : 1) + shapes.Count; bar.Maximum = stepCount; bar.Value = 0; bar.IsIndeterminate = runMode != "make"; bar.Visibility = Visibility.Visible;
            ShowResults(false); SetBusy(true);
            began = DateTime.Now;
            if (runMode == "make") Step("finding your face and timing your words..."); else Say("making the first version (the same steps as Make the video)...");
            try
            {
                proc = new Process { StartInfo = psi, EnableRaisingEvents = true };
                proc.OutputDataReceived += (s, e) => { if (e.Data != null) Dispatcher.BeginInvoke((Action)(() => Line(e.Data))); };
                proc.ErrorDataReceived += (s, e) => { if (e.Data != null) Dispatcher.BeginInvoke((Action)(() => { output.AppendLine(e.Data); })); };
                proc.Exited += (s, e) => Dispatcher.BeginInvoke((Action)Done, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
                proc.Start(); proc.BeginOutputReadLine(); proc.BeginErrorReadLine();
                if (runMode != "ai") try { proc.StandardInput.Close(); } catch { }
            }
            catch (Exception ex) { status.Text = "Could not start: " + ex.Message; status.Foreground = Coral; SetBusy(false); bar.Visibility = Visibility.Collapsed; }
        }

        void SetBusy(bool busy)
        {
            makeBtn.IsEnabled = !busy; if (busy) makeBtn.Content = "Working..."; stopBtn.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
            foreach (var c in new Control[] { takeBox, lookBox, modeMake, modeFix, modeAi, wideBox, tallBox, pausesBox }) c.IsEnabled = !busy;
            deepBox.IsEnabled = !busy && deepFilter != null;
        }

        void Step(string what) { stepN++; bar.Value = stepN - 1; Say("Step " + Math.Min(stepN, stepCount) + " of " + stepCount + ": " + what); }
        // what is happening, and how long it has been going, so a slow step never looks stuck
        void Say(string what)
        {
            stepText = what; status.Foreground = Gold;
            if (clock == null)
            {
                clock = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
                clock.Tick += (s, e) => { if (Running()) { var d = DateTime.Now - began; status.Text = stepText + "   (" + (int)d.TotalMinutes + ":" + d.Seconds.ToString("00") + " so far)"; } else clock.Stop(); };
            }
            status.Text = stepText; clock.Start();
        }

        void Line(string l)
        {
            output.AppendLine(l);
            if (l.Trim().Length == 0) return;
            log.AppendText(l + "\n"); log.ScrollToEnd();
            if (runMode == "make")
            {
                string key = l.StartsWith("DEPTH") ? "DEPTH" : l.StartsWith("GRADE") ? "GRADE" : l.StartsWith("EDIT 16x9") ? "W" : l.StartsWith("EDIT 9x16") ? "T" : "";
                if (key.Length > 0 && key != lastStep)
                {
                    bool depthThenGrade = lastStep == "DEPTH" && key == "GRADE";     // both belong to the look's step
                    lastStep = key;
                    var est = Regex.Match(l, @"\((about \d+ min)\)");
                    string what = key == "DEPTH" ? "measuring distance for the background blur (about as long as the take itself)..."
                        : key == "GRADE" ? (l.Contains("reusing") ? "your look is already on this take..." : "applying your look (the slow part" + (est.Success ? ", " + est.Groups[1].Value : "") + ")...")
                        : key == "W" ? "cutting the wide video..." : "cutting the tall video and drawing the captions...";
                    if (depthThenGrade) Say("Step " + Math.Min(stepN, stepCount) + " of " + stepCount + ": " + what); else Step(what);
                }
                if (l.StartsWith("QA checking")) Say("Checking the finished video (faces, cuts, sound, captions)...");
                if (l.StartsWith("DONE ")) finished = true;
                return;
            }
            // the fix loop and the review: its own lines, in its own words
            if (!l.StartsWith("AGENT ")) return;
            string t = l.Substring(6).Trim();
            if (t.StartsWith("ASK ")) { AskAi(); return; }
            if (t.StartsWith("this run would use your AI") || (aiLines.Count > 0 && aiLines.Count < 4 && l.StartsWith("AGENT   "))) { aiLines.Add(t); return; }
            var done = Regex.Match(t, @"^done in .*?: (.+?) \(\d+ fault");
            if (done.Success) { finished = true; resultDir = done.Groups[1].Value.Trim(); return; }
            Say(char.ToUpper(t[0]) + (t.Length > 230 ? t.Substring(1, 229) + "..." : t.Substring(1)));
        }

        // Nothing goes to an AI without a yes: agent_edit.py prints what it would send and waits for y or n on its input.
        void AskAi()
        {
            string text = "After the video is made and checked on this PC, this run would send to your AI:\n\n" +
                string.Join("\n", aiLines.Skip(1).Select(x => "    " + Regex.Replace(x, @"\s{2,}", "  ")).ToArray()) +
                "\n\nSend it when the time comes?\n\nYes: your AI reviews the edit.\nNo: the video is made and fixed on this PC only. Nothing is sent.";
            bool yes;
            if (test.ContainsKey("answer")) { yes = test["answer"] == "y"; log.AppendText("[test] the question was:\n" + text + "\n[test] answered " + (yes ? "y" : "n") + "\n"); }
            else yes = MessageBox.Show(this, text, "Send to your AI?", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes;
            try { proc.StandardInput.WriteLine(yes ? "y" : "n"); proc.StandardInput.Flush(); proc.StandardInput.Close(); } catch { }
            Say(yes ? "Your AI will be asked after the video is made. Making the first version..." : "No AI in this run. Making the first version...");
        }

        void Done()
        {
            SetBusy(false); bar.Visibility = Visibility.Collapsed; bar.IsIndeterminate = false;
            string all = output.ToString().Trim();
            if (runMode == "make" && finished) resultDir = System.IO.Path.Combine(Project(), "edit");
            if (!finished)
            {
                makeBtn.Content = "Try again";
                if (stopped) { status.Foreground = Dim; status.Text = "Stopped. Nothing of yours was changed."; }
                else
                {
                    status.Foreground = Coral;
                    var last = all.Split('\n').Select(x => x.Trim()).Where(x => x.Length > 0).LastOrDefault() ?? "";
                    last = Regex.Replace(last, @"^AGENT ", "");
                    var ns = Regex.Match(all, @"PLAN no script at (.+?\.txt)");
                    status.Text = ns.Success ? "I need the script this take was read from, to time the captions, and it is not where it was: " + ns.Groups[1].Value + ". Put the text file back there and try again."
                        : "The video was not finished. " + (last.Length > 260 ? last.Substring(0, 260) : last);
                    log.Text = all.Length > 6000 ? all.Substring(all.Length - 6000) : all; log.ScrollToEnd();
                }
                resultDir = FindResult(); ShowResults(resultDir != null);
                if (test.ContainsKey("go")) TestEnd("failed");
                return;
            }
            makeBtn.Content = "Make it again";
            bool w = File.Exists(Out("_16x9")), t = File.Exists(Out("_9x16"));
            if (runMode == "make")
            {
                // the quality check's verdict (qa_edit.py): a video with a FAIL is shown as needing a look, not as ready
                var fails = all.Split('\n').Select(x => x.Trim()).Where(x => x.StartsWith("QA   FAIL")).Select(x => x.Substring(9).Trim()).ToList();
                if (fails.Count > 0)
                {
                    status.Foreground = Gold;
                    status.Text = "Done, but the quality check found " + fails.Count + " problem" + (fails.Count == 1 ? "" : "s") + ": " + (fails[0].Length > 150 ? fails[0].Substring(0, 150) : fails[0]) +
                        (fails.Count > 1 ? " (and more)." : ".") + " Press \"What the check found\" for the full list.";
                }
                else { status.Foreground = Green; status.Text = "Done. Your video is ready" + (w && t ? ", wide and tall." : ".") + " It passed the quality check."; }
            }
            else
            {
                var m = Regex.Match(all, @"\((\d+) fault\(s\), (\d+) warning\(s\)\)");
                int f = m.Success ? int.Parse(m.Groups[1].Value) : 0, wn = m.Success ? int.Parse(m.Groups[2].Value) : 0;
                status.Foreground = f > 0 ? Gold : Green;
                status.Text = "Done. The check now finds " + f + " fault" + (f == 1 ? "" : "s") + " and " + wn + " warning" + (wn == 1 ? "" : "s") + ". Press \"What was fixed\" to read what was changed and what is left for you.";
            }
            ShowResults(true);
            if (test.ContainsKey("go")) { if (test.ContainsKey("export")) { Snap("done"); Export(); } else TestEnd("done"); }
        }

        // ------------------------------------------------------------------ checking the window without a person
        void Snap(string name)
        {
            string shot; if (!test.TryGetValue("shot", out shot)) return;
            try
            {
                UpdateLayout();
                var fe = (FrameworkElement)Content; double k = 1.25;
                var bmp = new RenderTargetBitmap((int)(fe.ActualWidth * k), (int)(fe.ActualHeight * k), 96 * k, 96 * k, PixelFormats.Pbgra32);
                var dv = new DrawingVisual();
                using (var dc = dv.RenderOpen()) { dc.DrawRectangle(Back, null, new Rect(0, 0, fe.ActualWidth, fe.ActualHeight)); dc.DrawRectangle(new VisualBrush(fe), null, new Rect(0, 0, fe.ActualWidth, fe.ActualHeight)); }
                bmp.Render(dv);
                var enc = new PngBitmapEncoder(); enc.Frames.Add(BitmapFrame.Create(bmp));
                using (var fs = File.Create(shot + "_" + name + ".png")) enc.Save(fs);
            }
            catch (Exception ex) { try { File.WriteAllText(shot + "_" + name + ".err.txt", ex.ToString()); } catch { } }
        }
        void RunTest()
        {
            Snap("start");
            string shot; if (test.TryGetValue("shot", out shot)) try { File.WriteAllLines(shot + "_takes.txt", takeBox.Items.Cast<ComboBoxItem>().Select(i => (string)i.Content).ToArray()); } catch { }
            if (test.ContainsKey("go")) Make(); else if (test.ContainsKey("export")) Export(); else Close();
        }
        void TestEnd(string name)
        {
            Snap(name);
            string shot; if (test.TryGetValue("shot", out shot)) try { File.WriteAllText(shot + "_" + name + ".txt", status.Text + "\n\nresult folder: " + resultDir + "\n\n" + log.Text); } catch { }
            Close();
        }
    }
}
