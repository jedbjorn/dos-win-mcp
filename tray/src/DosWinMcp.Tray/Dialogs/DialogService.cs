// Adapted from rst-c src/RST.UI/Dialogs/DialogService.cs (itself from splash-it and gantt-it), same owner.
// Changes: namespaces; only ShowMessage, Confirm (the update's "Quit the agents first?") and Choose (the tray's "Stop the
// service too?"); a dialog with no owner (the
// window is closed, Quit came from the icon's menu) opens centred on the screen and shows in the taskbar.

using System.Windows;

namespace DosWinMcp.Tray.Dialogs;

/// <summary>Opens the tray's modal dialogs, owned by its window when it is open.</summary>
public sealed class DialogService
{
    public DialogService(Window? owner = null) => Owner = owner;

    public Window? Owner { get; set; }

    public void ShowMessage(string title, string message, string automationId = MessageDialog.MessageId) =>
        Show(new MessageDialog(new MessageDialogModel(title, title, message), automationId));

    /// <summary>A yes-or-cancel question: true when the user clicked <paramref name="confirmText"/>.</summary>
    public bool Confirm(string title, string heading, string message, string confirmText, string automationId)
    {
        var dialog = new MessageDialog(new MessageDialogModel(title, heading, message, confirmText, HasCancel: true), automationId);
        return Show(dialog) == true && dialog.Choice == DialogChoice.Primary;
    }

    /// <summary>
    /// A three-way choice: <paramref name="primaryText"/> (the default button), <paramref name="secondaryText"/>,
    /// and Cancel (Escape, or closing the dialog).
    /// </summary>
    public DialogChoice Choose(string title, string heading, string message, string primaryText, string secondaryText, string automationId)
    {
        var dialog = new MessageDialog(
            new MessageDialogModel(title, heading, message, primaryText, HasCancel: true) { SecondaryText = secondaryText },
            automationId);
        return Show(dialog) == true ? dialog.Choice : DialogChoice.Cancel;
    }

    private bool? Show(MessageDialog dialog)
    {
        if (Owner is { IsVisible: true } owner)
        {
            dialog.Owner = owner;
        }
        else
        {
            dialog.WindowStartupLocation = WindowStartupLocation.CenterScreen;
            dialog.ShowInTaskbar = true;
            dialog.Topmost = true;
        }
        return dialog.ShowDialog();
    }
}
