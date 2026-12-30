Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
mainPy = fso.BuildPath(scriptDir, "main.py")
extraArgs = ""
If WScript.Arguments.Count = 0 Then
    extraArgs = " --minimized"
Else
    For i = 0 To WScript.Arguments.Count - 1
        arg = Replace(WScript.Arguments(i), """", """""")
        extraArgs = extraArgs & " """ & arg & """"
    Next
End If
shell.Run "pythonw.exe """ & mainPy & """" & extraArgs, 0, False
