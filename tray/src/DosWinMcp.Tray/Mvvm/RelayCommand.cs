// Adapted from rst-c src/RST.UI/Mvvm/RelayCommand.cs and AsyncRelayCommand.cs (themselves from splash-it and gantt-it), same owner.
// Changes: namespace; a handler that throws is logged (the tray's Log) instead of going through RST's UiGuard and toast.

using System.Runtime.CompilerServices;
using System.Windows.Input;
using DosWinMcp.Tray.Shell;

namespace DosWinMcp.Tray.Mvvm;

/// <summary>An <see cref="ICommand"/> over delegates. CanExecute is re-queried through <see cref="CommandManager"/>.</summary>
public sealed class RelayCommand(Action execute, Func<bool>? canExecute = null, [CallerArgumentExpression(nameof(execute))] string? site = null) : ICommand
{
    public event EventHandler? CanExecuteChanged
    {
        add => CommandManager.RequerySuggested += value;
        remove => CommandManager.RequerySuggested -= value;
    }

    public bool CanExecute(object? parameter) => canExecute?.Invoke() ?? true;

    public void Execute(object? parameter)
    {
        if (!CanExecute(parameter)) return;
        try
        {
            execute();
        }
        catch (Exception ex)
        {
            Log.Error(ex, "UI: {Site} failed", site);
        }
    }

    /// <summary>Asks every command to re-evaluate CanExecute.</summary>
    public static void Refresh() => CommandManager.InvalidateRequerySuggested();
}

/// <summary>A command whose handler takes the bound <c>CommandParameter</c>.</summary>
public sealed class RelayCommand<T>(Action<T> execute, Func<T, bool>? canExecute = null, [CallerArgumentExpression(nameof(execute))] string? site = null) : ICommand
{
    public event EventHandler? CanExecuteChanged
    {
        add => CommandManager.RequerySuggested += value;
        remove => CommandManager.RequerySuggested -= value;
    }

    // A null parameter answers as if no predicate existed: WPF may query CanExecute
    // before the CommandParameter binding resolves, and doesn't always ask again.
    public bool CanExecute(object? parameter) =>
        parameter is T value ? canExecute?.Invoke(value) ?? true : canExecute is null;

    public void Execute(object? parameter)
    {
        if (parameter is not T value || !CanExecute(value)) return;
        try
        {
            execute(value);
        }
        catch (Exception ex)
        {
            Log.Error(ex, "UI: {Site} failed", site);
        }
    }
}

/// <summary>An <see cref="ICommand"/> over an async handler: awaited, so a failure is logged, never lost in a discarded task.</summary>
public sealed class AsyncRelayCommand(Func<Task> execute, Func<bool>? canExecute = null, [CallerArgumentExpression(nameof(execute))] string? site = null) : ICommand
{
    public event EventHandler? CanExecuteChanged
    {
        add => CommandManager.RequerySuggested += value;
        remove => CommandManager.RequerySuggested -= value;
    }

    public bool CanExecute(object? parameter) => canExecute?.Invoke() ?? true;

    public async void Execute(object? parameter)
    {
        if (!CanExecute(parameter)) return;
        try
        {
            await execute();
        }
        catch (Exception ex)
        {
            Log.Error(ex, "UI: {Site} failed", site);
        }
    }
}

/// <summary>An async command whose handler takes the bound <c>CommandParameter</c>.</summary>
public sealed class AsyncRelayCommand<T>(Func<T, Task> execute, Func<T, bool>? canExecute = null, [CallerArgumentExpression(nameof(execute))] string? site = null) : ICommand
{
    public event EventHandler? CanExecuteChanged
    {
        add => CommandManager.RequerySuggested += value;
        remove => CommandManager.RequerySuggested -= value;
    }

    public bool CanExecute(object? parameter) =>
        parameter is T value ? canExecute?.Invoke(value) ?? true : canExecute is null;

    public async void Execute(object? parameter)
    {
        if (parameter is not T value || !CanExecute(value)) return;
        try
        {
            await execute(value);
        }
        catch (Exception ex)
        {
            Log.Error(ex, "UI: {Site} failed", site);
        }
    }
}
