# YasCareer mobile shell (Capacitor)

A thin Android/iOS app. It shows a "Server address" screen (`www/index.html`), then opens your YasCareer server in the app's web view. The Python backend does not run on the phone.

- Server side: start YasCareer on your computer and allow the phone's address, e.g. `YASCAREER_ALLOWED_HOSTS=192.168.1.10 yascareer --host 0.0.0.0`. This exposes your job data to your local network: use it on a trusted network only. Emulator: address `10.0.2.2:<port>`.
- Android: JDK 21, `npm ci && npx cap sync android && cd android && ./gradlew assembleDebug`. Android 17+ asks for the local-network permission on first start.
- iOS: `npx cap sync ios`, then build the `App` scheme in Xcode (simulator needs no signing). A device or App Store build needs an Apple Developer account.
- Verified: Android emulator (API 37) shows the real YasCareer UI; iOS simulator shows the connect screen (the connection itself was not tried on iOS).
