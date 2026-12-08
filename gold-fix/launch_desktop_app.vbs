Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
serverDir = fso.GetParentFolderName(WScript.ScriptFullName)

' Python server ko background mein chalao (window hidden). Errors server_error.log mein jayenge.
WshShell.CurrentDirectory = serverDir
WshShell.Run "cmd /c ((if exist ""%LOCALAPPDATA%\Programs\Python\Python312\python.exe"" ""%LOCALAPPDATA%\Programs\Python\Python312\python.exe"" gold_ui_server.py) || (if exist ""%LOCALAPPDATA%\Programs\Python\Python311\python.exe"" ""%LOCALAPPDATA%\Programs\Python\Python311\python.exe"" gold_ui_server.py) || (where py.exe >nul 2>&1 && py gold_ui_server.py) || python gold_ui_server.py) > server_error.log 2>&1", 0, False

' Fixed sleep ki jagah: server ke /api/status ka jawab aane tak wait (max ~45 sec)
ready = False
For i = 1 To 90
    WScript.Sleep 500
    On Error Resume Next
    Set http = CreateObject("MSXML2.XMLHTTP")
    http.Open "GET", "http://127.0.0.1:5050/api/status", False
    http.Send
    If Err.Number = 0 Then
        If http.Status = 200 Then ready = True
    End If
    Err.Clear
    On Error GoTo 0
    If ready Then Exit For
Next

If ready Then
    WshShell.Run "http://127.0.0.1:5050"
Else
    MsgBox "Gold Desk server start nahi hua. Detail ke liye server_error.log dekhein ya run_ui.bat chalayein.", 48, "Gold MT5 Desk"
End If
