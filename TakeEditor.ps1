# Starts the Take Editor window: compiles TakeEditor.cs in memory (C# 5, .NET Framework) and runs it. There is no .exe.
# Usage: powershell -STA -ExecutionPolicy Bypass -File TakeEditor.ps1
# -Take "<video file>" opens with that take picked (the Teleprompter's "Make the video" starts it this way).
# -Test "key=value;..." is for checking the window without a person (see TakeEditor.cs).
param([string]$Test = '', [string]$Take = '')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
try {
    Add-Type -Namespace TakeEditorNative -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr v);'
    [TakeEditorNative.Dpi]::SetProcessDpiAwarenessContext([IntPtr](-4)) | Out-Null
    $names = 'PresentationFramework', 'PresentationCore', 'WindowsBase', 'System.Xaml'
    foreach ($n in $names) { Add-Type -AssemblyName $n }
    $loaded = [AppDomain]::CurrentDomain.GetAssemblies()
    $refs = foreach ($n in $names) { ($loaded | Where-Object { $_.GetName().Name -eq $n } | Select-Object -First 1).Location }
    $refs = @($refs | Where-Object { $_ }) + 'System.Xml.dll', 'System.Core.dll'
    Add-Type -Path (Join-Path $here 'TakeEditor.cs') -ReferencedAssemblies ($refs | Select-Object -Unique)
    [TakeEditorApp.App]::Run($here, $Test, $Take)
} catch {
    $msg = $_.Exception.ToString()
    $dir = Join-Path $env:LOCALAPPDATA 'TakeEditor'; New-Item -ItemType Directory -Force $dir | Out-Null
    $msg | Out-File -Encoding utf8 (Join-Path $dir 'window_error.log') -Append
    if ($Test) { Write-Output $msg; exit 1 }
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show(($msg.Substring(0, [Math]::Min(1500, $msg.Length))), 'Take Editor could not start') | Out-Null
    exit 1
}
