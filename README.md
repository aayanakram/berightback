# Be Right Back

Leave your laptop on the library table. Your phone tells you when someone looks at it, touches it or
takes it, with a picture.

![The app when it is off, armed, and after you come back](docs/screens.png)

For Windows 10 and 11. You need a webcam, a phone (iPhone or Android) and an internet connection. Free,
with no account.

## Install

1. Download `BeRightBackSetup.exe` from the [latest release](../../releases/latest) and open it.
2. Windows may say "Windows protected your PC", because the app is not signed with a paid certificate.
   Click **More info**, then **Run anyway**.
3. The app opens and takes you through three steps: camera, PIN, phone.

If Windows blocks the app and offers no way to continue, Smart App Control is on. It refuses every
unsigned app.

## Use

- **Arm:** press **Arm**, or Ctrl+Alt+G, or tap **Arm** on your phone. After a short countdown the
  screen locks.
- **Disarm:** tap **Disarm** on your phone. Or unlock Windows and type your PIN in the app.
- **Look yourself:** tap **Picture now** on your phone while it is armed.

Closing the window leaves the app running next to the clock, so that your phone can still arm it.

You get an alert when someone looks at the screen for 5 seconds, when the laptop is moved, touched,
unplugged or closed, when a USB device is connected or removed, and when the laptop goes silent.
Settings lets you switch each one off, change the distance and add a loud alarm.

## Limits

- It warns you. It cannot stop a thief, and it does not replace a cable lock or your own eyes.
- It needs the internet. Without it, only the "Laptop went silent" alert reaches you, after 5 minutes.
- Closing the lid puts most laptops to sleep. You get an alert, but it stops watching.
- On battery, some laptops switch the camera off after a while. The app tells you when that happened;
  [this is how to prevent it](docs/DETAILS.md#sleep-and-the-lid).

## Privacy

- Video is analysed on your laptop. Nobody is recognised, and no faces are remembered.
- A picture and a 5-second clip are kept only when something happens, and deleted after 7 days.
- Alert pictures pass through [ntfy.sh](https://ntfy.sh), which deletes them after 3 hours. You can
  switch pictures off, or use Telegram instead.
- Your phone is connected by a secret topic name. Anyone who has it can read your alerts and disarm the
  guard, so do not share it.
- You may be recording other people. Check the rules of the place and the country you are in.

## More

[Tuning, sleep settings, running from source, development](docs/DETAILS.md)

## Licence

[MIT](LICENSE). The libraries inside the app have their own licences, listed in
`THIRD-PARTY-LICENSES.txt` in the installed folder.

The two face models in `laptop_guard/models` are Google's, from
[MediaPipe](https://github.com/google-ai-edge/mediapipe), under the
[Apache License 2.0](laptop_guard/models/LICENSE). The photo in `tests` is by NASA and in the public
domain.
