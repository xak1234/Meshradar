' hidden.vbs - run a PowerShell script with no window (used by the scheduled tasks).
' Usage: wscript.exe hidden.vbs "C:\path\script.ps1" [args...]
Set sh = CreateObject("WScript.Shell")
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & WScript.Arguments(0) & """"
For i = 1 To WScript.Arguments.Count - 1
  cmd = cmd & " " & WScript.Arguments(i)
Next
sh.Run cmd, 0, True
