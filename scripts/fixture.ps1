param(
    [string]$LogPath = (Join-Path $env:TEMP "dos-win-mcp-fixture.jsonl"),
    [string]$Title = "DOS Win MCP Trial"
)

$ErrorActionPreference = "Stop"
$LogPath = [System.IO.Path]::GetFullPath($LogPath)
Write-Host "Fixture evidence: $LogPath"

Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

public sealed class TrialWindow : Form
{
    [DllImport("user32.dll")]
    private static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr window);

    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();

    private readonly string logPath;
    private readonly Label counterLabel;
    private readonly Label taskLabel;
    private int count;
    private bool moved;

    private TrialWindow(string path, string title)
    {
        logPath = path;
        Text = title;
        StartPosition = FormStartPosition.Manual;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(704, 472);
        Location = new Point(Screen.PrimaryScreen.WorkingArea.Left + 12,
                             Screen.PrimaryScreen.WorkingArea.Top + 12);

        var grid = new DataGridView {
            Name = "unitsGrid",
            AccessibleName = "Trial Units Table",
            Location = new Point(24, 24),
            Size = new Size(656, 138),
            RowHeadersVisible = false,
            ReadOnly = true,
            AllowUserToAddRows = false,
            AllowUserToDeleteRows = false,
            AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill
        };
        grid.Columns.Add("discipline", "Discipline");
        grid.Columns.Add("system", "System");
        grid.Columns.Add("precision", "Precision");
        grid.Rows.Add("Architecture", "Metric", "2");
        grid.Rows.Add("Mechanical", "Imperial", "3");
        grid.Rows.Add("Electrical", "Metric", "4");
        grid.SelectionChanged += delegate { grid.ClearSelection(); };
        Controls.Add(grid);

        var canvas = new TrialCanvas {
            AccessibleName = "Trial Canvas",
            Location = new Point(24, 184),
            Size = new Size(656, 128)
        };
        canvas.Observed += hit => Observe(hit ? "canvas_hit" : "canvas_miss");
        var canvasMenu = new ContextMenuStrip();
        canvasMenu.Items.Add("Describe Canvas", null, delegate { Observe("canvas_described"); });
        canvasMenu.Items.Add("Reset Counter", null, delegate {
            count = 0;
            counterLabel.Text = "Counter: 0";
            Observe("counter_reset");
        });
        canvas.ContextMenuStrip = canvasMenu;
        Controls.Add(canvas);

        Controls.Add(ActionButton("Open Project Units", 24, delegate {
            BeginInvoke((Action)delegate {
                OpenModal("Project Units", "Review the trial project units.", "expected");
            });
        }));
        Controls.Add(ActionButton("Open Alternate Modal", 192, delegate {
            BeginInvoke((Action)delegate {
                OpenModal("Unexpected Units Warning", "A different units warning was opened.", "unexpected");
            });
        }));
        Controls.Add(ActionButton("Move Fixture", 360, delegate {
            MoveFixture();
        }));
        Controls.Add(ActionButton("Increment Counter", 528, delegate {
            count++;
            counterLabel.Text = "Counter: " + count;
            Observe("counter_incremented");
        }));
        counterLabel = new Label {
            Text = "Counter: 0",
            Location = new Point(24, 382),
            AutoSize = true
        };
        Controls.Add(counterLabel);
        Controls.Add(new Label { Text = "Display units", Location = new Point(360, 382), AutoSize = true });
        var units = new ComboBox {
            Name = "displayUnits",
            AccessibleName = "Display Units",
            DropDownStyle = ComboBoxStyle.DropDownList,
            Location = new Point(528, 378),
            Size = new Size(152, 24)
        };
        units.Items.AddRange(new object[] { "Metric", "Imperial", "Survey" });
        units.SelectedIndex = 0;
        units.SelectionChangeCommitted += delegate { Observe("units_selected", (string)units.SelectedItem); };
        Controls.Add(units);
        // Work that finishes later. The background task leaves the window responsive and still,
        // and the blocking task holds the UI thread, as a long load does.
        taskLabel = new Label { Text = "Task: idle", Location = new Point(360, 428), AutoSize = true };
        Controls.Add(taskLabel);
        Controls.Add(ActionButton("Run Background Task", 24, delegate {
            taskLabel.Text = "Task: working";
            Observe("task_started");
            var timer = new System.Windows.Forms.Timer { Interval = 2500 };
            timer.Tick += delegate {
                timer.Stop();
                timer.Dispose();
                taskLabel.Text = "Task: complete";
                Observe("task_completed");
            };
            timer.Start();
        }, 420));
        Controls.Add(ActionButton("Run Blocking Task", 192, delegate {
            Observe("blocking_started");
            System.Threading.Thread.Sleep(2500);
            taskLabel.Text = "Task: unblocked";
            Observe("blocking_completed");
        }, 420));
        Shown += delegate { Observe("fixture_ready"); };
    }

    private static Button ActionButton(string name, int left, Action action, int top = 333)
    {
        var button = new Button {
            Text = name,
            AccessibleName = name,
            Location = new Point(left, top),
            Size = new Size(152, 34)
        };
        button.Click += delegate { action(); };
        return button;
    }

    private void OpenModal(string title, string message, string kind)
    {
        using (var dialog = new Form {
            Text = title,
            ClientSize = new Size(400, 165),
            StartPosition = FormStartPosition.CenterParent,
            FormBorderStyle = FormBorderStyle.FixedDialog,
            AutoScaleDimensions = new SizeF(96, 96),
            AutoScaleMode = AutoScaleMode.Dpi,
            MinimizeBox = false,
            MaximizeBox = false,
            ShowInTaskbar = false
        })
        {
            var label = new Label { Text = message, Location = new Point(24, 30), AutoSize = true };
            var cancel = new Button {
                Text = "Cancel",
                AccessibleName = "Cancel",
                Location = new Point(278, 104),
                Size = new Size(96, 32),
                DialogResult = DialogResult.Cancel
            };
            dialog.Controls.Add(label);
            dialog.Controls.Add(cancel);
            dialog.CancelButton = cancel;
            dialog.Shown += delegate { Observe("modal_" + kind + "_opened"); };
            dialog.ShowDialog(this);
            Observe("modal_" + kind + "_closed");
        }
    }

    private void MoveFixture()
    {
        var area = Screen.FromControl(this).WorkingArea;
        moved = !moved;
        int left = area.Left + Math.Min(moved ? 108 : 12, Math.Max(0, area.Width - Width));
        int top = area.Top + Math.Min(moved ? 56 : 12, Math.Max(0, area.Height - Height));
        Location = new Point(left, top);
        Observe("fixture_moved");
    }

    private void Observe(string kind, string detail = "")
    {
        string line = string.Format(CultureInfo.InvariantCulture,
            "{{\"event\":\"{0}\",\"dpi\":{1},\"counter\":{2},\"utc\":\"{3:O}\",\"owner_focused\":{4},\"detail\":\"{5}\"}}\n",
            kind, GetDpiForWindow(Handle), count, DateTime.UtcNow, GetForegroundWindow() == Handle ? "true" : "false",
            detail);
        File.AppendAllText(logPath, line, new UTF8Encoding(false));
    }

    public static void Run(string path, string title)
    {
        SetThreadDpiAwarenessContext(new IntPtr(-4));
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        File.WriteAllText(path, "", new UTF8Encoding(false));
        Application.Run(new TrialWindow(path, title));
    }
}

public sealed class TrialCanvas : Control
{
    public event Action<bool> Observed;

    public TrialCanvas()
    {
        AccessibleRole = AccessibleRole.Pane;
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
    }

    private Rectangle Target
    {
        get { return new Rectangle(Width * 5 / 8, Height / 4, Width / 4, Height / 2); }
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        e.Graphics.Clear(Color.FromArgb(239, 242, 245));
        using (var fill = new SolidBrush(Color.FromArgb(19, 114, 232)))
            e.Graphics.FillRectangle(fill, Target);
        e.Graphics.DrawString("Custom-drawn canvas", Font, Brushes.Black, Width / 20f, Height / 2f);
    }

    protected override void OnMouseDown(MouseEventArgs e)
    {
        base.OnMouseDown(e);
        if (e.Button == MouseButtons.Left && Observed != null)
            Observed(Target.Contains(e.Location));
    }
}
'@

[TrialWindow]::Run($LogPath, $Title)
