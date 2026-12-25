Set WshShell = CreateObject("WScript.Shell")
Set Shortcut = WshShell.CreateShortcut("C:\\Users\\Hp extra\\Desktop\\ALIEN.lnk")
Shortcut.TargetPath = "C:\\Users\\Hp extra\\Desktop\\AlienbotDashboard\\dist\\ALIEN.exe"
Shortcut.WorkingDirectory = "C:\\Users\\Hp extra\\Desktop\\AlienbotDashboard"
Shortcut.WindowStyle = 1
Shortcut.Save()
WScript.Echo "Shortcut created successfully"
