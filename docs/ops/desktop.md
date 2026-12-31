# Desktop apps: setup and the laptop test

Enzo can use your desktop apps for a task you approve once (ADR 0035). It asks again before it
sends, buys, deletes, enters a password or card, or goes into another app. Esc stops it, in Enzo
or anywhere on the screen.

## macOS: two switches, once

They are for **Enzo** itself (its icon is in the list), not for your terminal. The first task that needs one opens the
right page of System Settings and waits up to two minutes for you:

1. **Accessibility**: Enzo reads your apps' windows, clicks and types. A task can't start without it.
2. **Screen & System Audio Recording**: Enzo sees pictures of the screen. Without it, or when macOS asks again (about
   once a month; no app can turn that off) and nobody answers, a task goes on with the windows' text.

They stay on when Enzo is updated. You turned on your terminal for Enzo 0.4.1 or older? Turn on Enzo the next time a
task asks; the terminal can go off. `enzo doctor` shows both, `allowed (Enzo)` when they are on. Only when you turned the
background off (`enzo service remove`) macOS asks for the app you start Enzo from again.

## Linux

An X11 session with the accessibility bus (GNOME and KDE have it; elsewhere
`sudo apt install at-spi2-core`). Wayland sessions are not supported yet. `enzo doctor` shows the
display and how many apps share their elements.

## Laptop test (macOS)

1. Ask for the task of step 2 with both switches off: the Accessibility page opens. Turn on Enzo: the task goes on by
   itself. `enzo doctor` then shows `allowed (Enzo)`.
2. Open Notes. In Enzo: "Use Notes to write a note titled Enzo test with three lines".
   Check: one card naming Notes; then steps run without cards ("Typing into …"); the terminal
   shows "Enzo is using your computer: Notes · esc stops it"; a notification says the same.
3. "Look at my screen and tell me what is on it" (a model that can see): any other app's windows
   are black in the image it describes (ask it); the menu bar is visible; Notes itself is **not**
   black (the Dock keeps a see-through layer over the whole screen, #86).
4. Clicks (#86): "In Notes, click New Note, then click the File menu". Both clicks happen (a new
   note opens; the File menu drops down), with no "there is no window at that point". Then
   `enzo logs -n 400 --json | grep '"desktop\.'`: a `desktop.shot` line has `screen` in points
   (a 14" MacBook Pro: `[0, 0, 1512, 982]`), `pixels` twice that on Retina (`backing_scale`
   2.0) and `sent` at most 1280 wide; there is no `desktop.no_window` line. If a click still
   fails, that line lists the point and every window's owner, frame (points) and kind
   (app/system/overlay): paste it into #86.
5. Mail (or Messages): "Write to <your own address> saying hi, and send it". The click on Send
   (or Cmd+Shift+D, or Enter in the message box) shows a card with what the window holds; nothing
   is sent until you say yes.
6. Open any app's sign-in with a password field. Ask Enzo to sign in without giving the
   password: it refuses and asks you to type it. Give it in your message: a card asks first, and
   the screenshot shows the field black.
7. During a long typing task, press Esc **in Notes itself** (not in Enzo): Enzo stops within a
   second and the sign goes. Then press Esc in Enzo's terminal during another task: same.
8. Ask it to use Terminal, Safari or System Settings: it refuses in plain words.
9. `enzo logs` holds no image data and no typed passwords.
10. Following Enzo (#87), with Notes in front and Enzo's terminal behind it: "Write a note in Notes, then
    click Delete Note". Check: a dark pill at the top of the screen says "Enzo is using Notes · esc stops";
    an orange ring moves to each field and button Enzo uses; clicks and typing still land (the pill and
    ring never take a click); each step in the chat ends "· via Enzo's desktop control". When the delete
    asks, a notification says "Enzo is waiting for your OK", the terminal bell rings once and the card has
    a double border titled the same. Ask "look at my screen": the description never mentions an orange
    ring or Enzo's pill. Decline, then press Esc in Notes: the pill and ring are gone.
