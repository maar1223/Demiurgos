' Demiurgos launcher shim (ASCII-only on purpose: no BOM, no accents).
'
' Why this file exists: a .lnk whose target is powershell.exe always opens a
' console window while the launcher boots, and the owner does not want a
' PowerShell window popping on every start (the Linux entry never does).
' wscript.exe is a GUI host, so WshShell.Run with window style 0 starts the
' stack with no console at all.
'
' The app root is derived from this file's own location, so the shortcut
' survives a move or an update: <app>\scripts\lib\demiurgos-launch.vbs.
Option Explicit

Dim fso, sh, here, appRoot, ps, launcher, cmd, headless

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

' Optional first argument: "headless" boots without a browser. The auto-start
' task uses it so a recovery never pops a window on the user.
headless = ""
If WScript.Arguments.Length > 0 Then
    If LCase(WScript.Arguments(0)) = "headless" Then headless = " -NoBrowser"
End If

here = fso.GetParentFolderName(WScript.ScriptFullName)
appRoot = fso.GetParentFolderName(fso.GetParentFolderName(here))

ps = sh.ExpandEnvironmentStrings("%SystemRoot%") & _
     "\System32\WindowsPowerShell\v1.0\powershell.exe"

If fso.FileExists(appRoot & "\scripts\start-demiurgos.ps1") Then
    launcher = appRoot & "\scripts\start-demiurgos.ps1"
Else
    launcher = appRoot & "\start-demiurgos.ps1"
End If

sh.CurrentDirectory = appRoot
cmd = """" & ps & """ -NoProfile -ExecutionPolicy Bypass -File """ & launcher & """ start" & headless
sh.Run cmd, 0, False
