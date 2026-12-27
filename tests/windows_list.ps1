# Lists the visible top-level windows of one program, for the release check.
param([Parameter(Mandatory)][int]$Id)
if (-not ('SandookWindows' -as [type])) {
Add-Type -TypeDefinition @'
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public class SandookWindow { public long Handle; public string Title; public string Class; public bool Minimised; public bool Hung; public bool Front; public int Width; public int Height; }
public static class SandookWindows {
  delegate bool Each(IntPtr h, IntPtr p);
  [StructLayout(LayoutKind.Sequential)] struct Rect { public int L, T, R, B; }
  [DllImport("user32.dll")] static extern bool EnumWindows(Each e, IntPtr p);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint id);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsHungAppWindow(IntPtr h);
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Rect r);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
  public static List<SandookWindow> Of(int id) {
    var all = new List<SandookWindow>();
    EnumWindows((h, p) => {
      uint owner; GetWindowThreadProcessId(h, out owner);
      if (owner == (uint)id && IsWindowVisible(h)) {
        var t = new StringBuilder(256); GetWindowTextW(h, t, 256); var c = new StringBuilder(256); GetClassNameW(h, c, 256); Rect r; GetWindowRect(h, out r);
        all.Add(new SandookWindow { Handle = h.ToInt64(), Title = t.ToString(), Class = c.ToString(), Minimised = IsIconic(h), Hung = IsHungAppWindow(h), Front = GetForegroundWindow() == h, Width = r.R - r.L, Height = r.B - r.T });
      }
      return true; }, IntPtr.Zero);
    return all;
  }
}
'@
}
[SandookWindows]::Of($Id)
