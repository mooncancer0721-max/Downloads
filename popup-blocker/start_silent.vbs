Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
mainPy = fso.BuildPath(scriptDir, "main.py")
extraArgs = ""
For i = 0 To WScript.Arguments.Count - 1
    arg = Replace(WScript.Arguments(i), """", """""")
    extraArgs = extraArgs & " """ & arg & """"
Next
shell.Run "pythonw.exe """ & mainPy & """" & extraArgs, 0, False
