# The renter's phone in the Mobile space, 2 January 2027

What was tried on the owner's computer, with the trial image of this branch:

- Google's own `adb` 37.0.3 inside the Mobile space, downloaded from Google during the trial;
- a **false phone** (`fake-phone.mjs`) behind the real `phone.js`, joined to the space by its local channel (`phone-trial.mjs`).

Results: `adb devices` shows the phone as `device`; a command gets its answer; 30,000,000 bytes sent to the phone arrive
whole (same SHA-256 as the source, `13aad254…6832`) in about 4 seconds on the local network of the computer; when the page
closes, the phone leaves the list.

**Not tried yet**: a real phone on a real USB cable, the browser's own USB window, the direct link between two computers
with a phone, and Android Studio installing an application on it.
