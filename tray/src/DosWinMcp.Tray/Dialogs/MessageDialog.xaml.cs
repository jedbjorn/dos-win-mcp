// Copied from rst-c src/RST.UI/Dialogs/MessageDialog.xaml.cs (itself from splash-it and gantt-it), same owner.
// Changes: namespaces; no items list; the tray's strings for OK and Cancel; FirstFrame cloaking in the dark theme.

using System.Windows;
using System.Windows.Automation;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Theming;

namespace DosWinMcp.Tray.Dialogs;

/// <summary>
/// A small modal message or confirmation. One window class serves every
/// message so they look alike; the window's AutomationId says which one it is.
/// </summary>
public partial class MessageDialog : Window
{
    public const string MessageId = "MessageDialog";

    public MessageDialog(MessageDialogModel model, string automationId)
    {
        ArgumentNullException.ThrowIfNull(model);
        InitializeComponent();
        DarkTitleBar.Attach(this);
        FirstFrame.Attach(this);
        DataContext = model;
        AutomationProperties.SetAutomationId(this, automationId);
        if (model.Danger)
        {
            // Destructive confirmations: Enter means Cancel; it takes a deliberate click.
            ConfirmButton.Style = (Style)FindResource("DangerFilledButton");
            ConfirmButton.IsDefault = false;
            CancelButton.IsDefault = true;
            Loaded += (_, _) => CancelButton.Focus();
        }
    }

    /// <summary>Which button closed the dialog: Confirm (primary), the second action, or Cancel.</summary>
    public DialogChoice Choice { get; private set; } = DialogChoice.Cancel;

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        Choice = DialogChoice.Primary;
        DialogResult = true;
    }

    private void OnSecondary(object sender, RoutedEventArgs e)
    {
        Choice = DialogChoice.Secondary;
        DialogResult = true;
    }
}

/// <summary>What a <see cref="MessageDialog"/> shows.</summary>
public sealed record MessageDialogModel(
    string Title,
    string Heading,
    string Message,
    string? ConfirmText = null,
    bool HasCancel = false,
    bool Danger = false)
{
    /// <summary>A second action between Confirm and Cancel (null: none).</summary>
    public string? SecondaryText { get; init; }

    public bool HasSecondary => !string.IsNullOrEmpty(SecondaryText);

    /// <summary>The confirm button's text: as given, or OK.</summary>
    public string ConfirmText { get; init; } = ConfirmText ?? TrayStrings.Common_OK;

    /// <summary>The cancel button's text: Cancel, or No for a Yes/No question.</summary>
    public string CancelText { get; init; } = TrayStrings.Common_Cancel;
}

/// <summary>The answer to a three-way <see cref="MessageDialog"/>.</summary>
public enum DialogChoice
{
    Cancel,
    Secondary,
    Primary,
}
