// Adapted from rst-c src/RST.Tests/Updates/UpdateTestDoubles.cs (ManualTimeProvider), same owner.
// Changes: namespace; RST's installer and catalog doubles left out.
//
// A TimeProvider whose clock moves only when a test says so. Advance() fires every timer that comes due on the way, in
// order, at its own due time, so a test runs 48 hours of the tray's update loop in milliseconds.

namespace DosWinMcp.Tray.Tests;

internal sealed class ManualTimeProvider : TimeProvider
{
    private readonly object _gate = new();
    private readonly List<ManualTimer> _timers = new();
    private DateTimeOffset _now;

    public ManualTimeProvider(DateTimeOffset start) => _now = start;

    public override DateTimeOffset GetUtcNow()
    {
        lock (_gate) return _now;
    }

    public override long GetTimestamp() => GetUtcNow().UtcTicks;

    public override long TimestampFrequency => TimeSpan.TicksPerSecond;

    public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
    {
        var timer = new ManualTimer(this, callback, state);
        lock (_gate) _timers.Add(timer);
        timer.Change(dueTime, period);
        return timer;
    }

    /// <summary>How many timers are armed now.</summary>
    public int ArmedTimers
    {
        get { lock (_gate) return _timers.Count(t => t.Due is not null); }
    }

    /// <summary>
    /// Moves the clock forward by <paramref name="by"/>, firing each timer at its due time on the way (on this thread).
    /// <paramref name="afterFire"/> runs after each fire, at that moment (tests wait for the check it started).
    /// </summary>
    public void Advance(TimeSpan by, Action? afterFire = null)
    {
        DateTimeOffset target;
        lock (_gate) target = _now + by;
        while (true)
        {
            ManualTimer? next;
            lock (_gate)
            {
                next = _timers.Where(t => t.Due is { } d && d <= target).OrderBy(t => t.Due).FirstOrDefault();
                if (next is null)
                {
                    _now = target;
                    return;
                }
                if (next.Due > _now) _now = next.Due!.Value;
                next.Due = next.Period > TimeSpan.Zero ? _now + next.Period : null;
            }
            next.Fire();
            afterFire?.Invoke();
        }
    }

    /// <summary>
    /// The PC sleeps for <paramref name="by"/>: the wall clock moves on, and every armed timer is pushed back by the
    /// same amount, as Windows timers pause in sleep. Nothing fires.
    /// </summary>
    public void Sleep(TimeSpan by) => Shift(by);

    /// <summary>
    /// The wall clock is set forward (or, negative, back) by <paramref name="by"/>: a timer's wait is relative, so
    /// every armed timer is still the same time away. Nothing fires.
    /// </summary>
    public void JumpClock(TimeSpan by) => Shift(by);

    private void Shift(TimeSpan by)
    {
        lock (_gate)
        {
            _now += by;
            foreach (var t in _timers)
                if (t.Due is { } due) t.Due = due + by;
        }
    }

    /// <summary>The longest wait System.Threading.Timer accepts (uint.MaxValue - 1 ms, about 49.7 days).</summary>
    public static readonly TimeSpan MaxTimerWait = TimeSpan.FromMilliseconds(uint.MaxValue - 1.0);

    private sealed class ManualTimer : ITimer
    {
        private readonly ManualTimeProvider _owner;
        private readonly TimerCallback _callback;
        private readonly object? _state;

        public ManualTimer(ManualTimeProvider owner, TimerCallback callback, object? state)
        {
            _owner = owner;
            _callback = callback;
            _state = state;
        }

        public DateTimeOffset? Due { get; set; }

        public TimeSpan Period { get; private set; }

        public bool Change(TimeSpan dueTime, TimeSpan period)
        {
            // As the real timer: a wait over about 49.7 days, or negative (other than infinite), throws.
            if (dueTime != Timeout.InfiniteTimeSpan && (dueTime < TimeSpan.Zero || dueTime > MaxTimerWait))
                throw new ArgumentOutOfRangeException(nameof(dueTime), dueTime, "the timer refuses this wait");
            if (period != Timeout.InfiniteTimeSpan && (period < TimeSpan.Zero || period > MaxTimerWait))
                throw new ArgumentOutOfRangeException(nameof(period), period, "the timer refuses this period");
            lock (_owner._gate)
            {
                Period = period == Timeout.InfiniteTimeSpan ? TimeSpan.Zero : period;
                Due = dueTime == Timeout.InfiniteTimeSpan ? null : _owner._now + dueTime;
            }
            return true;
        }

        public void Fire() => _callback(_state);

        public void Dispose()
        {
            lock (_owner._gate)
            {
                Due = null;
                _owner._timers.Remove(this);
            }
        }

        public System.Threading.Tasks.ValueTask DisposeAsync()
        {
            Dispose();
            return default;
        }
    }
}
