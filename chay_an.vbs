' Chay file .bat ma khong hien cua so cmd (Task Scheduler goi file nay).
' Cach dung: wscript.exe chay_an.vbs ten_file.bat
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
WScript.Quit sh.Run("""" & dir & "\" & WScript.Arguments(0) & """", 0, True)
