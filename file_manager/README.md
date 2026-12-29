# AMBY File Manager

Start from the workspace root with `python -m file_manager`, or double-click
`Run File Manager.bat` in the workspace root on Windows.

The app scans visible files directly inside the Windows Desktop, Downloads,
Documents, Pictures, Videos, and Music known folders. It does not recursively
scan subfolders. When the app starts and every 30 seconds while it remains open,
it automatically moves those files under `Sorted\<Category>` in the same folder.
Files are never deleted. Use **Undo last batch** to restore the most recent batch
when the original paths are available.

History is saved under `%LOCALAPPDATA%\AmbyFileManager\history.json` on Windows.
