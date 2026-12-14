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
        public static void Run(string here, string test, string take)
        {
            var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
            var w = new EditorWindow(here, test ?? "", take ?? "");
            app.Run(w);
        }
    }

    public class EditorWindow : Window
    {
        static SolidColorBrush B(byte r, byte g, byte b) { var x = new SolidColorBrush(Color.FromRgb(r, g, b)); x.Freeze(); return x; }
        static readonly Brush Back = B(0x10, 0x14, 0x16), Ink = B(0xE8, 0xEC, 0xEC), Dim = B(0x8A, 0x96, 0x98), Coral = B(0xFF, 0x80, 0x66),
            Panel = B(0x1C, 0x23, 0x26), Green = B(0x7B, 0xD3, 0x8A), Gold = B(0xF4, 0xD6, 0x6F);

        string activeLook = "evening";
        readonly string here, python, deepFilter, stateFile; readonly Dictionary<string, string> test = new Dictionary<string, string>();
        readonly Dictionary<string, string> state = new Dictionary<string, string>();
        ComboBox takeBox, lookBox; RadioButton modeMake, modeReview, modeFix, modeAll; TextBlock fixNote; CheckBox wideBox, tallBox, deepBox, pausesBox;
        TextBlock status, takeNote; ProgressBar bar; TextBox log; WrapPanel results;
        Button makeBtn, stopBtn, wideBtn, tallBtn, folderBtn, checkBtn, fixedBtn, notesBtn, exportBtn, brollBtn, musicBtn;
        string voiceFile, pickFile; TextBlock voiceNote, pickNote; TextBox pickFrom, pickTo; Expander moreBox;
        Process proc, reviewProc; readonly StringBuilder output = new StringBuilder(); readonly List<string> aiLines = new List<string>();
        string take, resultDir, lastStep = "", stepText = "", runMode = "", madeShapes = "", madeExtra = ""; int stepN, stepCount; bool finished, stopped; DateTime began;
        System.Windows.Threading.DispatcherTimer clock;

        public EditorWindow(string here, string testSpec, string startTake)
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
            var head = new DockPanel();
            var setBtn = Btn("Settings", false, Settings); setBtn.Margin = new Thickness(8, 4, 0, 0); setBtn.VerticalAlignment = VerticalAlignment.Top; DockPanel.SetDock(setBtn, Dock.Right);
            setBtn.ToolTip = "Your AI and its model, which reviewers run, how many fix rounds, the music folder, and which pictures may be offered.";
            head.Children.Add(setBtn);
            head.Children.Add(new TextBlock { Text = "Take Editor", Foreground = Ink, FontSize = 24, FontWeight = FontWeights.Bold });
            root.Children.Add(head);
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
            modeMake = Radio("Make the video", "Cuts, look, sound, captions and a quality check, all on this PC.");
            modeReview = Radio("Review the video (AI) for issues", "Your own AI reads the captions and the measurements of the finished video and lists the issues. The video is not changed. A window shows what would be sent and asks first.");
            modeFix = Radio("Fix it on this PC with the AI's suggestions", "");
            fixNote = (TextBlock)((StackPanel)modeFix.Content).Children[1];
            modeAll = Radio("Make it, fix it, then review it", "All three in one go, to leave running. It asks once, before it starts, whether your AI may be sent the review. It asks again before any word is changed.");
            string m = Get("mode", "make"); (m == "all" || m == "ai" ? modeAll : m == "fix" ? modeFix : m == "review" ? modeReview : modeMake).IsChecked = true;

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
            root.Children.Add(modeMake); root.Children.Add(modeReview); root.Children.Add(modeFix); root.Children.Add(modeAll);
            root.Children.Add(cols);

            // ---- more for this take: a voice fixed in another program, a line read again
            var more = new StackPanel { Margin = new Thickness(0, 8, 0, 0) };
            more.Children.Add(Label("A voice track you fixed in another program"));
            voiceNote = new TextBlock { Foreground = Dim, FontSize = 12.5, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 4) };
            more.Children.Add(voiceNote);
            var vrow = new WrapPanel();
            vrow.Children.Add(Btn("Choose the fixed voice...", false, () => { string f = PickFile("Sound files|*.wav;*.flac;*.mp3;*.m4a|All files|*.*", "Choose the voice track you fixed"); if (f != null) { voiceFile = f; ShowMore(); } }));
            vrow.Children.Add(Btn("Use the editor's own sound", false, () => { voiceFile = null; ShowMore(); }));
            more.Children.Add(vrow);
            more.Children.Add(new TextBlock { Height = 8 });
            more.Children.Add(Label("A line you read again later (pickup)"));
            pickNote = new TextBlock { Foreground = Dim, FontSize = 12.5, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 4) };
            more.Children.Add(pickNote);
            var prow = new WrapPanel();
            pickFrom = new TextBox { Width = 64, FontSize = 14, Margin = new Thickness(6, 0, 6, 6), VerticalContentAlignment = VerticalAlignment.Center, ToolTip = "Where the bad line starts in the take, as minutes:seconds (1:07) or seconds (67)." };
            pickTo = new TextBox { Width = 64, FontSize = 14, Margin = new Thickness(6, 0, 6, 6), VerticalContentAlignment = VerticalAlignment.Center, ToolTip = "Where the bad line ends in the take, as minutes:seconds (1:15) or seconds (75)." };
            prow.Children.Add(new TextBlock { Text = "Replace the take from", Foreground = Ink, FontSize = 14, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 0, 6) });
            prow.Children.Add(pickFrom);
            prow.Children.Add(new TextBlock { Text = "to", Foreground = Ink, FontSize = 14, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 0, 6) });
            prow.Children.Add(pickTo);
            prow.Children.Add(Btn("Choose the new recording...", false, () => { string f = PickFile("Video takes|*.mp4;*.mov;*.mkv|All files|*.*", "Choose the recording of the line read again"); if (f != null) { pickFile = f; ShowMore(); } }));
            prow.Children.Add(Btn("No pickup", false, () => { pickFile = null; pickFrom.Text = ""; pickTo.Text = ""; ShowMore(); }));
            more.Children.Add(prow);
            moreBox = new Expander { Margin = new Thickness(0, 12, 0, 0), Foreground = Ink, Content = more,
                Header = new TextBlock { Text = "More for this take: a voice fixed in another program, a line read again", Foreground = Ink, FontSize = 14 } };
            root.Children.Add(moreBox);
            if (test.ContainsKey("voice")) voiceFile = test["voice"];
            if (test.ContainsKey("pickup")) { var pp = test["pickup"].Split('|'); if (pp.Length == 3) { pickFrom.Text = pp[0]; pickTo.Text = pp[1]; pickFile = pp[2]; } }
            if (test.ContainsKey("more")) moreBox.IsExpanded = true;
            ShowMore();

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
            notesBtn = Btn("What the review found", false, OpenNotes);
            exportBtn = Btn("Send it to another editor", false, Export);
            exportBtn.ToolTip = "Writes the cut as a timeline for DaVinci Resolve, Premiere, Final Cut, Kdenlive or Shotcut, with the sound as WAV files.";
            brollBtn = Btn("Add pictures (b-roll)", false, Broll);
            brollBtn.ToolTip = "An expert reads the captions and names moments for a picture. Free libraries are searched (public domain only). You choose from a list; nothing is added until you approve. The pictures you approve fill the frame while you carry on in a circle.";
            musicBtn = Btn("Add music", false, Music);
            musicBtn.ToolTip = "A mixer reads the captions and the list of tracks in your Video Music folder and suggests where music would help. You play and tick what you want; nothing is added until you approve. Only tracks with a licence note beside them are ever used.";
            foreach (var b in new[] { wideBtn, tallBtn, folderBtn, checkBtn, notesBtn, fixedBtn, exportBtn, brollBtn, musicBtn }) results.Children.Add(b);
            root.Children.Add(results);
            log = new TextBox { IsReadOnly = true, Background = Panel, Foreground = Dim, BorderThickness = new Thickness(0), FontFamily = new FontFamily("Consolas"), FontSize = 12,
                Height = 150, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Auto, TextWrapping = TextWrapping.NoWrap,
                Margin = new Thickness(0, 10, 0, 0), Visibility = Visibility.Collapsed };
            root.Children.Add(log);
            Content = new ScrollViewer { Content = root, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };

            FillTakes(test.ContainsKey("take") ? test["take"] : startTake.Length > 0 && File.Exists(startTake) ? System.IO.Path.GetFullPath(startTake) : Get("take", ""));
            takeBox.SelectionChanged += (s, e) => { voiceFile = null; pickFile = null; pickFrom.Text = ""; pickTo.Text = ""; ShowMore(); LookForTake(); ShowExisting(); };
            LookForTake();
            foreach (var r in new[] { modeMake, modeReview, modeFix, modeAll }) r.Checked += (s, e) => ShowExisting();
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
        bool Reviewing() { return reviewProc != null && !reviewProc.HasExited; }
        string Mode() { return modeAll.IsChecked == true ? "all" : modeFix.IsChecked == true ? "fix" : modeReview.IsChecked == true ? "review" : "make"; }

        // The newest review of this edit that has answers: <edit>\review\round_N\findings.json
        string ReviewRound()
        {
            try
            {
                string r = System.IO.Path.Combine(resultDir ?? "?", "review"); if (!Directory.Exists(r)) return null;
                return Directory.GetDirectories(r, "round_*").Where(d => File.Exists(System.IO.Path.Combine(d, "findings.json")))
                    .OrderByDescending(d => { int n; return int.TryParse(System.IO.Path.GetFileName(d).Substring(6), out n) ? n : 0; }).FirstOrDefault();
            }
            catch { return null; }
        }
        // what the window made this edit with (look, noise, pauses, shapes), so "Fix it" builds the same video
        string OptionsFile(string dir) { return System.IO.Path.Combine(dir ?? "?", "window_options.txt"); }
        string[] SavedOptions() { try { var l = File.ReadAllLines(OptionsFile(resultDir), Encoding.UTF8); if (l.Length >= 2) return l; } catch { } return null; }
        string askedRound = "";
        string ReviewStamp() { try { string r = ReviewRound(); return r == null ? "" : r + File.GetLastWriteTimeUtc(System.IO.Path.Combine(r, "findings.json")).Ticks; } catch { return ""; } }
        static bool NeedsYes(string round)
        {
            try
            {
                if (File.Exists(System.IO.Path.Combine(round, "decisions.json"))) return false;
                return Regex.IsMatch(File.ReadAllText(System.IO.Path.Combine(round, "findings.json"), Encoding.UTF8), "\"group\"\\s*:\\s*\"yes\"");
            }
            catch { return false; }
        }
        void OpenNotes()
        {
            string r = ReviewRound(); if (r == null) return;
            foreach (string n in new[] { "REVIEW.md", "findings.md", "findings.json" }) { string f = System.IO.Path.Combine(r, n); if (File.Exists(f)) { OpenText(f); return; } }
        }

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
                state["mode"] = Mode();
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
        string PickFile(string filter, string title)
        {
            var dlg = new Microsoft.Win32.OpenFileDialog { Filter = filter, Title = title };
            string cur = Take(); try { dlg.InitialDirectory = cur != null ? System.IO.Path.GetDirectoryName(cur) : TakesRoot(); } catch { }
            return dlg.ShowDialog(this) == true ? dlg.FileName : null;
        }
        void ShowMore()
        {
            voiceNote.Text = voiceFile != null ? "Using: " + voiceFile + "\nIt is used as it is, and it must be the same length as the cut."
                : "None: the editor masters the voice itself. To fix it elsewhere: make the video once, click \"Send it to another editor\", fix the voice_raw WAV there, save it at the same length, then choose it here and make the video again.";
            pickNote.Text = pickFile != null ? "New recording: " + pickFile + "\nThe same words are found in it. Give the start and the end of the bad line in the take."
                : "None. To replace a line you flubbed: record only that line again, then give where the bad line starts and ends in the take and choose the new recording.";
            voiceNote.Foreground = voiceFile != null ? Gold : Dim; pickNote.Foreground = pickFile != null ? Gold : Dim;
            if (voiceFile != null || pickFile != null) moreBox.IsExpanded = true;
        }
        static double Clock(string t)
        {
            // "1:07.5" or "67.5" -> seconds; -1 when it is neither
            t = (t ?? "").Trim().Replace(',', '.'); double m = 0, s; var p = t.Split(':');
            if (p.Length > 2 || t.Length == 0) return -1;
            if (p.Length == 2 && !double.TryParse(p[0], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out m)) return -1;
            if (!double.TryParse(p[p.Length - 1], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out s)) return -1;
            return m < 0 || s < 0 ? -1 : m * 60 + s;
        }
        // the switches for "More for this take"; null (and a line in the status) when what was typed cannot be used
        string MoreArgs()
        {
            string a = "";
            if (voiceFile != null)
            {
                if (!File.Exists(voiceFile)) { status.Foreground = Coral; status.Text = "The fixed voice track is not there any more: " + voiceFile; return null; }
                a += " --voice " + Q(voiceFile);
            }
            if (pickFile != null)
            {
                double t0 = Clock(pickFrom.Text), t1 = Clock(pickTo.Text);
                if (!File.Exists(pickFile)) { status.Foreground = Coral; status.Text = "The new recording is not there any more: " + pickFile; return null; }
                if (t0 < 0 || t1 < 0 || t1 - t0 < 0.5)
                { moreBox.IsExpanded = true; status.Foreground = Coral; status.Text = "For the line read again, give where the bad line starts and ends in the take, for example 1:07 and 1:15. The end must be after the start."; return null; }
                a += " --pickup " + Q(t0.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture) + "-" + t1.ToString("0.##", System.Globalization.CultureInfo.InvariantCulture) + "=" + pickFile);
            }
            return a;
        }
        void Settings()
        {
            string beside = ""; try { string t = Take(); if (t != null) beside = System.IO.Path.GetDirectoryName(System.IO.Path.GetDirectoryName(t)); } catch { }
            try
            {
                Process.Start(new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File " + Q(System.IO.Path.Combine(here, "settings_window.ps1"))
                    + (string.IsNullOrEmpty(beside) ? "" : " -Beside " + Q(beside))) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = here });
            }
            catch (Exception ex) { status.Foreground = Coral; status.Text = "The settings window could not be opened: " + ex.Message; }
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
            activeLook = active;
            lookBox.Items.Add(new ComboBoxItem { Content = "My look  (\"" + active + "\", the one picked in the Look window)", Tag = "" });
            try { foreach (var f in Directory.GetFiles(dir, "*.json").OrderBy(x => x)) { string n = System.IO.Path.GetFileNameWithoutExtension(f); lookBox.Items.Add(new ComboBoxItem { Content = n, Tag = n }); } } catch { }
            // the five starting styles of the Teleprompter's Look window, fitted to the take by fit_look.py (Dec 13: "why is
            // the dramatic look not in the Take Editor")
            foreach (string st in new[] { "Cinematic", "Natural", "Dramatic", "Beauty", "Even" })
                lookBox.Items.Add(new ComboBoxItem { Content = st + "  (a style, fitted to this take: colour balanced, exposed for your face)", Tag = "style:" + st.ToLower() });
            lookBox.Items.Add(new ComboBoxItem { Content = "No look  (the picture as it was recorded; much quicker)", Tag = "-" });
            string want = Get("look", "");
            foreach (ComboBoxItem it in lookBox.Items) if ((string)it.Tag == want) lookBox.SelectedItem = it;
            if (lookBox.SelectedItem == null) lookBox.SelectedIndex = 0;
        }
        // A recording from somewhere else gets no look unless one is picked, so the box says so instead of "My look".
        bool Outside() { string t = Take(); return t != null && !Regex.IsMatch(System.IO.Path.GetFileName(t), @"_take_\d+"); }
        void LookForTake()
        {
            if (!Outside() || LookKey() != "") return;
            foreach (ComboBoxItem it in lookBox.Items) if ((string)it.Tag == "-") lookBox.SelectedItem = it;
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
            takeNote.Text = take + (Regex.IsMatch(System.IO.Path.GetFileName(take), @"_take_\d+") ? "" : "\nNot recorded with the Teleprompter, so it is treated as a finished recording: its picture and sound are kept as they came. No look is put on it unless you pick one by name, and your microphone's settings are not used. An upright video gets the tall shape only.");
            resultDir = FindResult();
            bool has = resultDir != null && (File.Exists(Out("_16x9")) || File.Exists(Out("_9x16")));
            ShowResults(resultDir != null);
            // reviewing and fixing need a finished video (the wide one, or the tall one of an upright recording)
            modeReview.IsEnabled = modeFix.IsEnabled = has;
            modeReview.Opacity = modeFix.Opacity = has ? 1 : 0.45;
            if (!has && (modeReview.IsChecked == true || modeFix.IsChecked == true)) { modeMake.IsChecked = true; return; }
            string round = has ? ReviewRound() : null;
            fixNote.Text = !has ? "Needs a finished video: make it first."
                : round != null ? "Makes the fixes the review asked for, and the ones this PC finds itself (long pauses, shots that are too short, cameras that differ in brightness, lip sync). Builds it again and keeps the better one. Asks before any word is changed."
                : "This video has no review yet, so only the fixes this PC finds itself would be made (long pauses, shots that are too short, cameras that differ in brightness, lip sync). Review it first to use the AI's suggestions.";
            string mode = Mode(); bool opts = mode == "make" || mode == "all" || (mode == "fix" && SavedOptions() == null);
            foreach (var c in new Control[] { lookBox, wideBox, tallBox, pausesBox }) c.IsEnabled = opts;
            deepBox.IsEnabled = opts && deepFilter != null;
            makeBtn.Content = mode == "review" ? "Review the video" : mode == "fix" ? "Fix the video" : mode == "all" ? "Make it, fix it, review it" : resultDir != null ? "Make it again" : "Make the video";
            status.Foreground = Dim;
            string where = resultDir != null ? System.IO.Path.GetFileName(resultDir) : "";
            status.Text = mode == "review" ? "The video in " + where + " will be reviewed" + (round != null ? " again (it has a review already: \"What the review found\" opens it)." : ".")
                : mode == "fix" ? "The video in " + where + " will be fixed. The fixed one goes in a new folder; this one is kept."
                : mode == "all" ? "Allow a good while: it is made, checked, fixed and made again, then reviewed. You can leave it running."
                : resultDir != null ? "This take already has a video (in " + where + "). Watch it, or make it again."
                : "Allow about three minutes for each minute of the take the first time. Most of that is the look; you can leave it running.";
        }

        void ShowResults(bool on)
        {
            bool w = on && File.Exists(Out("_16x9")), t = on && File.Exists(Out("_9x16"));
            wideBtn.Visibility = w ? Visibility.Visible : Visibility.Collapsed; tallBtn.Visibility = t ? Visibility.Visible : Visibility.Collapsed;
            folderBtn.Visibility = w || t ? Visibility.Visible : Visibility.Collapsed;
            checkBtn.Visibility = on && (File.Exists(Out("_16x9", "_QA.txt")) || File.Exists(Out("_9x16", "_QA.txt"))) ? Visibility.Visible : Visibility.Collapsed;
            fixedBtn.Visibility = on && FixedFile() != null ? Visibility.Visible : Visibility.Collapsed;
            notesBtn.Visibility = on && ReviewRound() != null ? Visibility.Visible : Visibility.Collapsed;
            exportBtn.Visibility = w || t ? Visibility.Visible : Visibility.Collapsed;
            brollBtn.Visibility = w || t ? Visibility.Visible : Visibility.Collapsed;
            musicBtn.Visibility = w || t ? Visibility.Visible : Visibility.Collapsed;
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
            if (Reviewing())
            { status.Foreground = Gold; status.Text = "The review window is already open. If you cannot see it, look for \"Review this edit\" on the taskbar."; return; }
            string ps1 = System.IO.Path.Combine(here, "review_window.ps1");
            if (resultDir == null || !File.Exists(ps1)) return;
            try
            {
                string before = ReviewStamp();
                reviewProc = new Process { EnableRaisingEvents = true, StartInfo = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File " + Q(ps1) + " " + Q(resultDir) + " -Take " + Q(Base()) + (test.ContainsKey("reviewtest") ? " -Test " + test["reviewtest"] : "")) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = here } };
                reviewProc.Exited += (s, e) => Dispatcher.BeginInvoke((Action)(() =>
                {
                    bool was = status.Text.StartsWith("The review window");
                    ShowExisting();
                    if (was)
                    {
                        bool got = ReviewStamp() != before;
                        status.Foreground = got ? Green : Dim;
                        status.Text = got ? "The review is done. \"What the review found\" opens its notes. To act on them, pick \"Fix it on this PC with the AI's suggestions\"."
                                          : "The review window was closed and no new review was made." + (ReviewRound() != null ? " The earlier review is still there." : "");
                    }
                    if (test.ContainsKey("reviewtest")) TestEnd("review");
                }));
                reviewProc.Start();
                status.Foreground = Gold; status.Text = "The review window is opening (a few seconds). It asks before anything is sent.";
            }
            catch (Exception ex) { status.Foreground = Coral; status.Text = "Could not start the review: " + ex.Message; }
        }

        // B-roll: research, then a list to approve, then (only for what was approved) a new video beside this one.
        void Broll()
        {
            if (resultDir == null || python == null) return;
            string dir = resultDir, video = Base() + (File.Exists(Out("_16x9")) ? "_16x9" : "_9x16");
            bool have = File.Exists(System.IO.Path.Combine(dir, "broll", "broll.json")), again = false;
            if (have)
            {
                var r = MessageBox.Show(this, "Pictures were already researched for this video.\n\nYes: open that list again (nothing is sent anywhere).\nNo: research again from the start.", "Add pictures (b-roll)", MessageBoxButton.YesNoCancel, MessageBoxImage.Question, MessageBoxResult.Yes);
                if (r == MessageBoxResult.Cancel) return;
                again = r == MessageBoxResult.Yes;
            }
            if (!again && MessageBox.Show(this, "To find pictures, the captions of this video (text only: no picture, no sound) go to your AI, which names the moments and the search words. Those search words then go to Wikimedia Commons, the Library of Congress and NASA.\n\nNothing is added to the video until you approve it in the list.\n\nSend the captions?", "Send to your AI?", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes)
            { status.Foreground = Dim; status.Text = "Nothing was sent. No pictures were looked for."; return; }
            brollBtn.IsEnabled = false; status.Foreground = Gold; status.Text = again ? "Opening the list of pictures..." : "An expert is choosing the moments, then the libraries are searched (about a minute)...";
            var psi = new ProcessStartInfo(python, "-u " + Q(System.IO.Path.Combine(here, "broll_run.py")) + " " + Q(dir) + " --video " + Q(video) + (again ? " --again" : " --yes"))
                { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = here, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            var sb = new StringBuilder();
            try
            {
                var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
                DataReceivedEventHandler line = (s, e) =>
                {
                    if (e.Data == null) return;
                    lock (sb) sb.AppendLine(e.Data);
                    if (e.Data.StartsWith("BROLL ")) { string t = e.Data.Substring(6); Dispatcher.BeginInvoke((Action)(() => { status.Foreground = Gold; status.Text = char.ToUpper(t[0]) + t.Substring(1); })); }
                };
                p.OutputDataReceived += line; p.ErrorDataReceived += line;
                p.Exited += (s, e) => Dispatcher.BeginInvoke((Action)(() =>
                {
                    brollBtn.IsEnabled = true; string all; lock (sb) all = sb.ToString().Trim();
                    string made = System.IO.Path.Combine(dir, video + "_broll.mp4");
                    if (all.Contains("BROLL wrote") && File.Exists(made))
                    {
                        status.Foreground = Green; status.Text = "Made " + video + "_broll.mp4 beside your video (the folder is open now). Your video itself is unchanged. BROLL_CREDITS.txt lists the pictures and their licences.";
                        if (test.Count == 0) Process.Start("explorer.exe", "/select,\"" + made + "\"");
                    }
                    else if (all.Contains("nothing was approved") || all.Contains("Nothing approved")) { status.Foreground = Dim; status.Text = "No picture was approved, so the video stays as it is."; }
                    else { status.Foreground = Coral; var last = all.Split('\n').Select(x => x.Trim()).LastOrDefault(x => x.Length > 0) ?? "no reason given"; status.Text = last.StartsWith("BROLL ") ? char.ToUpper(last[6]) + last.Substring(7) : "No b-roll video was made. " + last; }
                    log.Visibility = Visibility.Visible; log.Text = all;
                }));
                p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine();
            }
            catch (Exception ex) { brollBtn.IsEnabled = true; status.Foreground = Coral; status.Text = "Could not start: " + ex.Message; }
        }

        // Music: the mixer's suggestions from the owner's own folder, a list to approve, then a new video beside this one.
        void Music()
        {
            if (resultDir == null || python == null) return;
            string dir = resultDir, video = Base() + (File.Exists(Out("_16x9")) ? "_16x9" : "_9x16");
            bool have = File.Exists(System.IO.Path.Combine(dir, "music", "music.json")), again = false;
            if (have)
            {
                var r = MessageBox.Show(this, "Music was already suggested for this video.\n\nYes: open that list again (nothing is sent anywhere).\nNo: ask the mixer again.", "Add music", MessageBoxButton.YesNoCancel, MessageBoxImage.Question, MessageBoxResult.Yes);
                if (r == MessageBoxResult.Cancel) return;
                again = r == MessageBoxResult.Yes;
            }
            if (!again && MessageBox.Show(this, "To suggest music, the captions of this video and the names, folders and lengths of the tracks in your Video Music folder (text only: no sound, no picture) go to your AI.\n\nNothing is added to the video until you approve it in the list.\n\nSend the captions?", "Send to your AI?", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes)
            { status.Foreground = Dim; status.Text = "Nothing was sent. No music was suggested."; return; }
            musicBtn.IsEnabled = false; status.Foreground = Gold; status.Text = again ? "Opening the list of music..." : "A mixer is reading the captions and your track list (under a minute)...";
            var psi = new ProcessStartInfo(python, "-u " + Q(System.IO.Path.Combine(here, "music_run.py")) + " " + Q(dir) + " --video " + Q(video) + (again ? " --again" : " --yes"))
                { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = here, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            var sb = new StringBuilder();
            try
            {
                var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
                DataReceivedEventHandler line = (s, e) =>
                {
                    if (e.Data == null) return;
                    lock (sb) sb.AppendLine(e.Data);
                    if (e.Data.StartsWith("MUSIC ")) { string t = e.Data.Substring(6); Dispatcher.BeginInvoke((Action)(() => { status.Foreground = Gold; status.Text = char.ToUpper(t[0]) + t.Substring(1); })); }
                };
                p.OutputDataReceived += line; p.ErrorDataReceived += line;
                p.Exited += (s, e) => Dispatcher.BeginInvoke((Action)(() =>
                {
                    musicBtn.IsEnabled = true; string all; lock (sb) all = sb.ToString().Trim();
                    string made = System.IO.Path.Combine(dir, (File.Exists(System.IO.Path.Combine(dir, video + "_broll_music.mp4")) ? video + "_broll_music.mp4" : video + "_music.mp4"));
                    if (all.Contains("MUSIC wrote") && File.Exists(made))
                    {
                        status.Foreground = Green; status.Text = "Made " + System.IO.Path.GetFileName(made) + " beside your video (the folder is open now). Your video itself is unchanged. MUSIC_CREDITS.txt lists the tracks and their licences.";
                        if (test.Count == 0) Process.Start("explorer.exe", "/select,\"" + made + "\"");
                    }
                    else if (all.Contains("nothing was approved") || all.Contains("Nothing approved")) { status.Foreground = Dim; status.Text = "No music was approved, so the video stays as it is."; }
                    else { status.Foreground = Coral; var last = all.Split('\n').Select(x => x.Trim()).LastOrDefault(x => x.Length > 0) ?? "no reason given"; status.Text = last.StartsWith("MUSIC ") ? char.ToUpper(last[6]) + last.Substring(7) : "No video with music was made. " + last; }
                    log.Visibility = Visibility.Visible; log.Text = all;
                }));
                p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine();
            }
            catch (Exception ex) { musicBtn.IsEnabled = true; status.Foreground = Coral; status.Text = "Could not start: " + ex.Message; }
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
            if (shapes.Count == 0 && Mode() != "review" && Mode() != "fix") { status.Text = "Tick wide, tall or both first."; status.Foreground = Coral; return; }
            runMode = Mode();
            if (runMode == "review") { ReviewEdit(); return; }
            if (Reviewing()) { status.Foreground = Gold; status.Text = "Close the review window first."; return; }
            string look = LookKey();
            if (look == "" && Outside()) look = activeLook;       // "My look" picked on purpose for a recording from somewhere else
            string extra = (look == "-" ? " --no-grade" : look.Length > 0 ? " --look " + Q(look) : "") + (deepBox.IsChecked == true ? " --deep-clean" : "") + (pausesBox.IsChecked == true ? " --no-tighten" : "");
            string moreArgs = MoreArgs(); if (moreArgs == null) return;
            extra += moreArgs;
            string shapeList = string.Join(",", shapes), from = "";
            if (runMode == "fix")
            {
                // the same video as the one being fixed: the look and the rest it was made with, not today's ticks
                if (resultDir == null || !(File.Exists(Out("_16x9")) || File.Exists(Out("_9x16")))) return;
                var saved = SavedOptions(); if (saved != null) { shapeList = saved[0].Trim(); extra = saved[1].TrimEnd(); }
                string round = ReviewRound();
                // What would change the words (a cut, a caption's wording) is asked first, in the tick-box window.
                if (round != null && askedRound != round && test.Count == 0 && NeedsYes(round))
                {
                    askedRound = round;
                    try
                    {
                        var d = new Process { EnableRaisingEvents = true, StartInfo = new ProcessStartInfo("powershell.exe",
                            "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File " + Q(System.IO.Path.Combine(here, "review_decide.ps1")) + " " + Q(round)) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = here } };
                        d.Exited += (s2, e2) => Dispatcher.BeginInvoke((Action)(() => { makeBtn.IsEnabled = true; Make(); }));
                        d.Start(); makeBtn.IsEnabled = false;
                        status.Foreground = Gold; status.Text = "The review asked for changes to your words. A window lists them: tick the ones you want, then the fixing starts. Nothing is ticked for you.";
                        return;
                    }
                    catch { }
                }
                from = " --from " + Q(resultDir) + (round != null ? " --review " + Q(round) : "");
            }
            madeShapes = shapeList; madeExtra = extra;
            string args;
            if (runMode == "make") args = "-u " + Q(System.IO.Path.Combine(here, "make_edit.py")) + " " + Q(take) + " --shapes " + shapeList + extra;
            else args = "-u " + Q(System.IO.Path.Combine(here, "agent_edit.py")) + " " + Q(take) + " --shapes " + shapeList + from
                      + (runMode == "all" ? " --ai-default claude_code --ask" : " --ai off --ask") + (test.ContainsKey("extra") ? " " + test["extra"] : "") + (extra.Length > 0 ? " --" + extra : "");
            var psi = new ProcessStartInfo(python, args)
                { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true, WorkingDirectory = here,
                  StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"; psi.EnvironmentVariables["TAKEEDITOR_WINDOW"] = "1";
            output.Clear(); aiLines.Clear(); log.Text = ""; log.Visibility = Visibility.Visible; finished = false; stopped = false; lastStep = ""; stepN = 0;
            stepCount = 1 + (look == "-" ? 0 : 1) + shapes.Count; bar.Maximum = stepCount; bar.Value = 0; bar.IsIndeterminate = runMode != "make"; bar.Visibility = Visibility.Visible;
            ShowResults(false); SetBusy(true);
            began = DateTime.Now;
            if (runMode == "make") Step("finding your face and timing your words..."); else Say(runMode == "fix" ? "reading the check and the review of the video..." : "making the first version (the same steps as Make the video)...");
            try
            {
                proc = new Process { StartInfo = psi, EnableRaisingEvents = true };
                proc.OutputDataReceived += (s, e) => { if (e.Data != null) Dispatcher.BeginInvoke((Action)(() => Line(e.Data))); };
                proc.ErrorDataReceived += (s, e) => { if (e.Data != null) Dispatcher.BeginInvoke((Action)(() => { output.AppendLine(e.Data); })); };
                proc.Exited += (s, e) => Dispatcher.BeginInvoke((Action)Done, System.Windows.Threading.DispatcherPriority.ApplicationIdle);
                proc.Start(); proc.BeginOutputReadLine(); proc.BeginErrorReadLine();
                if (runMode != "all") try { proc.StandardInput.Close(); } catch { }
            }
            catch (Exception ex) { status.Text = "Could not start: " + ex.Message; status.Foreground = Coral; SetBusy(false); bar.Visibility = Visibility.Collapsed; }
        }

        void SetBusy(bool busy)
        {
            makeBtn.IsEnabled = !busy; if (busy) makeBtn.Content = "Working..."; stopBtn.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
            foreach (var c in new Control[] { takeBox, lookBox, modeMake, modeReview, modeFix, modeAll, wideBox, tallBox, pausesBox }) c.IsEnabled = !busy;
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
            if (finished && resultDir != null && (runMode != "fix" || !File.Exists(OptionsFile(resultDir))))
                try { File.WriteAllLines(OptionsFile(resultDir), new[] { madeShapes, madeExtra }, Encoding.UTF8); } catch { }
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
                string keep = status.Text; var kb = status.Foreground; ShowExisting(); status.Text = keep; status.Foreground = kb; makeBtn.Content = "Try again";
                if (test.ContainsKey("go")) TestEnd("failed");
                return;
            }
            string made = resultDir; ShowExisting(); resultDir = made; ShowResults(true);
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
                else { status.Foreground = Green; status.Text = "Done. Your video is ready" + (w && t ? ", wide and tall." : ".") + " It passed the quality check. Next, if you like: \"Review the video (AI) for issues\"."; }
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
            if (test.ContainsKey("go")) { Make(); if (runMode == "review" && !Reviewing()) TestEnd("noreview"); } else if (test.ContainsKey("export")) Export(); else Close();
        }
        void TestEnd(string name)
        {
            Snap(name);
            string shot; if (test.TryGetValue("shot", out shot)) try { File.WriteAllText(shot + "_" + name + ".txt", status.Text + "\n\nresult folder: " + resultDir + "\n\n" + log.Text); } catch { }
            Close();
        }
    }
}
