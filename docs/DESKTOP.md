# Windows app

## Install

1. Download `JARVIS-AI-windows.zip` from the [releases page](https://github.com/meenakshi2776/jarvis-ai-assistant/releases).
2. Right-click the zip, choose Properties, tick Unblock and click OK. Do this only for files you trust.
3. Extract it to a normal folder such as `C:\JARVIS AI`, not to OneDrive.
4. Start `JARVIS AI.exe`, and keep the `_internal` folder next to it.

The program is not signed with a paid certificate, so Windows can react in two ways:

- **"Windows protected your PC"**: choose More info, then Run anyway.
- **"An Application Control policy has blocked this file"**: this is Smart App Control in Windows 11. It appears most
  often when the program is started from a shortcut. Remove the shortcut, open the properties of `JARVIS AI.exe`, tick
  Unblock, and make the shortcut again. If the program itself is still blocked, install the website as an app instead.
  Turning Smart App Control off is not recommended, because it protects the whole computer.

## Run or build from source

```powershell
cd desktop
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
$env:JARVIS_SERVER_URL = "https://<address>"
.venv\Scripts\python run.py

# Build. server.txt sets the address that the app opens with.
"https://<address>" | Out-File -Encoding ascii -NoNewline server.txt
.venv\Scripts\pyinstaller --noconfirm jarvis.spec
```

## The local agent

The server cannot reach into a computer. During a chat in this app it can ask for one of seven actions by
name. The app decides, acts and reports the result.

| Action | Limits |
|---|---|
| Open an application | Only from the list you make, and without parameters |
| Open a website | `http` and `https` only |
| Open a document or folder | Inside folders you permit. Programs and scripts are refused |
| Search file names | Inside folders you permit |
| System information | System version, memory, disk, processor use and battery |
| Read or write the clipboard | Text only |

Each action is set to Ask, Allow or Off under This computer. All start as Ask, except system information. No
applications or folders are permitted at first. There is no way to run a command. The last 500 actions are
listed on the same page and stored only on the computer.

## Voice

Press the button or Ctrl+Space, speak, and press again. Recordings go to the server for recognition and are not
stored.

"Hey Jarvis" is off at first. Turn it on under Settings. Recognition runs on the computer with openWakeWord,
whose model is downloaded the first time and is licensed CC BY-NC-SA 4.0 for non-commercial use. Renaming the
assistant does not change the phrase. Closing the window keeps the app in the notification area; choose Quit
there to stop it.
