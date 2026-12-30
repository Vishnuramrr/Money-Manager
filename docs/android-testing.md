# Android AI Chat testing over USB

The desktop UI and API remain on loopback. USB reverse forwarding maps the Android phone's ports 5173 and 8000 to the existing PC services. No ledger, model, firewall, or app configuration changes are needed.

1. Keep the normal frontend (5173) and backend (8000) running.
2. Connect Android using a USB data cable. Enable Developer options and USB debugging; unlock the phone and accept the computer's debugging prompt.
3. From PowerShell run:

```powershell
& 'D:/Smart-Finance-AI/scripts/connect-android.ps1'
```

4. Open **http://127.0.0.1:5173/#chat** in Chrome on Android. Allow microphone permission when prompted. Tap the microphone to start and tap again to stop; review the transcript and Send.

Keep USB connected during testing. Re-run the script after reconnecting. If several devices are connected, pass `-Serial DEVICE_SERIAL`.

To remove only the two app mappings:

```powershell
& 'D:/Smart-Finance-AI/runtime/android-usb/platform-tools/adb.exe' -s DEVICE_SERIAL reverse --remove tcp:5173
& 'D:/Smart-Finance-AI/runtime/android-usb/platform-tools/adb.exe' -s DEVICE_SERIAL reverse --remove tcp:8000
```

Portable Platform Tools are stored under `runtime/android-usb`; they are not added to the system PATH. A Wi-Fi IP link alone is insufficient for the current loopback-only API and browser microphone setup.

References: [Android USB debugging](https://developer.android.com/tools/adb), [Chrome USB port forwarding](https://developer.chrome.com/docs/devtools/remote-debugging/local-server/).
