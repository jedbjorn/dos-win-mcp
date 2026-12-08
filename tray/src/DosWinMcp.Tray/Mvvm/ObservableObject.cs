// Copied from rst-c src/RST.UI/Mvvm/ObservableObject.cs (itself from splash-it and gantt-it), same owner. Changes: namespace.

using System.ComponentModel;
using System.Runtime.CompilerServices;

namespace DosWinMcp.Tray.Mvvm;

/// <summary>Plain <see cref="INotifyPropertyChanged"/> base for the view-models (gantt-it §8: no MVVM packages).</summary>
public abstract class ObservableObject : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;

    protected void OnPropertyChanged([CallerMemberName] string? propertyName = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    protected bool SetField<T>(ref T field, T value, [CallerMemberName] string? propertyName = null)
    {
        if (EqualityComparer<T>.Default.Equals(field, value)) return false;
        field = value;
        OnPropertyChanged(propertyName);
        return true;
    }
}
