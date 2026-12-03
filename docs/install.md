# Playing on your PC

For players: the launcher plays the game from your own TECHNIKA 3 client data on a Windows PC without changing it,
keeps your picture and sound settings, puts your card in and starts the game. This guide goes from the installer to
everyday play; to run a server for other players' PCs, see [Running a server](server.md).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/steps-dark.svg">
    <img alt="Playing in three steps. 1, Install: run the launcher's installer, which installs for your Windows user only, without administrator rights. 2, DISC CHECK: the launcher finds your client data and says what it is, here made-up client data in a folder that is READY, with its original PC client, its songs and jackets, only read and never changed. 3, PLAY: your card goes in and the game starts" src="images/steps-light.svg" width="100%">
  </picture>
</p>

## What you need

- 64-bit Windows 10 or 11 on an x64 processor, a graphics card with Direct3D 9 from any maker (shader model 3.0 for
  the picture's passes), and a mouse or a touch screen ([what it runs on](../README.md#what-it-runs-on)).
- Your own TECHNIKA 3 client data, with a client that runs on a PC, in a folder or in an archive
  ([The client data](client-data.md)). No game files come with openDMT3.
- To play on someone's server: its address, and an ID and password from its owner.

## Install

1. Get `opendmt3-launcher-0.8.0-windows-x64-installer.exe` from the
   [releases](https://github.com/kanggu12/openDMT3/releases/latest), or the installer on your server's **Download**
   page (its name carries the server's address).
2. Run it. Downloaded with a browser, it may make Windows say it protected your PC: **More info**, then **Run anyway**
   (the installer is not signed). Windows 11's Smart App Control, when it is on, blocks unsigned programs, this one
   among them, and has no **Run anyway**.
3. Choose **Install**. It installs for your Windows user only, with a desktop shortcut to the launcher and without
   administrator rights, and opens the launcher. One from a server's **Download** page says which server it is set up
   for, and the launcher opens on that server: its address is filled in on **LOG IN** (and **Online**), so you only
   connect and sign in.

In Windows PowerShell, the first two steps are these commands. A file `curl.exe` downloads is not marked as from the
internet, so step 2's question does not come; Smart App Control, when it is on, still blocks it:

```powershell
cd ~
curl.exe -LO https://github.com/kanggu12/openDMT3/releases/download/v0.8.0/opendmt3-launcher-0.8.0-windows-x64-installer.exe
.\opendmt3-launcher-0.8.0-windows-x64-installer.exe
```

Run again, the installer updates an older openDMT3, offers **Uninstall**, **Repair** or **Open openDMT3** over the
same version (**Uninstall** with the same choice as **Help**'s, below), and asks before going back from a newer one.
It closes an open launcher first, and does not go on while a game the launcher started is running (close the game,
then **Try again**).

### Checking a download

Each release lists the SHA-256 of its files in `opendmt3-0.8.0-sha256sums.txt`. In PowerShell, in the folder you
downloaded to, this prints the installer's, to compare with its line there:

```powershell
(Get-FileHash .\opendmt3-launcher-0.8.0-windows-x64-installer.exe -Algorithm SHA256).Hash
```

On Linux, `sha256sum -c --ignore-missing opendmt3-0.8.0-sha256sums.txt` checks every file of the release in the
folder. The launcher's own updates are checked by itself: it puts in only a package signed by the openDMT3 project
([Updates](#updates)).

## On Linux, with Wine

The launcher and the game are Windows programs. On Linux they run under Wine, as this project's own tests run them for
every release: Wine 11 from WineHQ's stable packages on Debian 12, from the installer to whole songs, card logins, the
in-game overlay, updates and **Repair**, drawn on the processor and on a graphics card.

1. Install Wine 11 or newer with its 32-bit part (WineHQ's `winehq-stable` package) and `winetricks`.
2. Add the one library the game needs that Wine does not have: `winetricks mfc42`.
3. Download the installer and run it; the launcher opens as on Windows:

   ```sh
   curl -LO https://github.com/kanggu12/openDMT3/releases/download/v0.8.0/opendmt3-launcher-0.8.0-windows-x64-installer.exe
   wine opendmt3-launcher-0.8.0-windows-x64-installer.exe
   ```

The launcher looks for client data in your Desktop, Downloads and Documents (Wine shows your own folders there), and
**Choose a folder...** takes any other. Two parts are Windows' own and do nothing under Wine: the desktop shortcut
(Windows makes it through PowerShell) and playing when Windows starts. Not tried yet: a Linux desktop's own graphics
driver and sound devices (the tests draw on Mesa and play to a silent device), and the Steam Deck.

## The first start

Between **Install** and **PLAY**, the launcher opens on its first-start guide, where **DISC CHECK** is the step that
finds your client data. Everything in it can be changed later:

1. **POWER ON**: the language (at first the one Windows is shown in), and what you need.
2. **DISC CHECK**: a card for each folder and archive found on this PC that holds client data, with its state
   (**READY**, **UNPACK**, or **DOES NOT WORK HERE** with the one thing to do), what it holds, and its buttons.
   **Choose a folder...** and **Choose an archive...** take one from anywhere, and **Unpack...** unpacks the client
   data from an archive ([The client data](client-data.md) has every form and what each line means).
3. **SOUND CHECK**: full screen or a window, a mouse or a touch screen, the volumes.
4. **LOG IN**: who plays: a player on this PC, a player on another server, or a guest offline (below).
5. **STAGE START**: what PLAY makes in openDMT3's own folder. Your client data stays as it is.

## Three ways to play

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/ways-to-play-dark.svg">
    <img alt="Three ways to play. On this PC: a server inside the launcher keeps the logins and the records in one file on this PC. Another server: the launcher and the game on your PC log in on a server someone runs, with an ID and a password from its owner, and the records stay on that server. Offline: no server; everyone plays as a guest with NO ID CARD, and no records are kept" src="images/ways-to-play-light.svg" width="100%">
  </picture>
</p>

| Way | Logins and records | What you need |
| :--- | :--- | :--- |
| **On this PC** | A server inside the launcher keeps them in one file on this PC | Nothing else |
| **Another server** | The server someone runs keeps them | Its address, and an ID and password from its owner; **Connection test** checks the address, the site, the game's port and the sign-in step by step ([troubleshooting](troubleshooting.md#the-game-does-not-log-in)) |
| **Offline** | None: everyone plays with **NO ID CARD** | Nothing else |

The **Online** page switches between them. On this PC, it also adds and removes players; the **Play** page chooses who
plays next. On another server, its address, the sign-in and the **Connection test** are parts of **Where you play**:
once the server answers it is said under the choice, with **Change** to connect to another, and you sign in once under
it (**Remember my ID on this PC** keeps the ID for the next time, never the password); the launcher asks the server for your card at every PLAY, and when that server does
not answer, PLAY stops and says so (choose **Offline** to play without it). A wrong ID or password is said under the
password in one sentence (the server never tells which), a server that does not answer with the way to the
**Connection test**. When the server no longer takes the sign-in (a new password, a signed-out token), the launcher
forgets it and the sign-in asks for the password again. **Sign out** ends the sign-in there, on this PC only.

## In the game

Clicking is touching, and holding the button down while moving is sliding. On a touch screen every finger plays, as on
the cabinet: hold a long note with one finger while the others tap; the game's menus take the first finger as a click.
**TOUCH to START** starts; the game is on FREE PLAY, so it needs no coins. The launcher has already put your card in: the game logs you in on its own.
**NO ID CARD** plays without logging in.

openDMT3 adds an overlay of its own over the game: frosted glass in the shapes of the game's own panels (their title
tab, metal frame and glossy buttons), in the launcher's language. Nothing of it is in the middle of the game, where
the notes come, and no key of the keyboard brings it:

<p align="center">
  <img src="images/ingame.png" alt="openDMT3's overlay over TECHNIKA 3's tutorial and title screen, in real frames. The overlay bar across the top: openDMT3's mark at its left, and at its right the menu, minimize, back to a window, and quit. The menu hangs from the bar under its button: BACK TO THE GAME, SHOW FPS ON, SOUND with an arrow to its panel, QUIT THE GAME in red. Under it, four pieces of other frames, two by two: the quit question hanging from the bar under the X, Quit the game?, with This play will not be recorded., KEEP PLAYING and QUIT THE GAME; the sound panel hanging from the bar under the X, Sound with a way back to the menu, and eight columns: MASTER, MUSIC and KEYS at 100, then the bands 60 at +3, 250 at 0, 1K at +2, 4K and 12K at 0; a notice hanging from the top edge of the title screen, Picture quality lowered to keep 60 FPS: now Smooth upscale; and the FPS counter in the bottom right corner where the game's FREE PLAY stood, a small card: FPS on a dark tag, 60 and 16.7 ms on its plate, a blue line along its foot" width="100%">
</p>

- **The overlay bar.** Tap the handle at the game's top center (a short line along the edge with a small tab and an
  arrow pointing down, blue under the pointer), or hold it half a second, or let the pointer rest on it or at the very
  top edge of the game with its button up, or draw a finger down from the top edge: the bar comes down over the game's
  own top bar, with openDMT3's mark at its left and, at its right, the menu, **minimize**, **full screen** (or back to a
  window) and the **X**.
- **When the bar comes and goes.** It comes only after the game has had no click or touch for 1.5 s, so a click or a
  held note at the top of a song never brings it. While a song plays, a tap on the handle is the game's. It also comes
  down by itself for 3 s when the game's first screen shows and after each switch between a window and full screen, so
  you see where it is. It slides down out of the game's top edge, its foot first, in about a fifth of a second, and back
  up into it; a pointer that comes back while it goes up turns it back from where it is, and with Windows' animation
  effects off it comes and goes at once. It stays 0.6 s after the pointer leaves it; a click on the game takes it away
  at once.
- **The quit question.** The X asks first, in a sheet that comes out from under the bar below the X: **Quit the game?**,
  with **KEEP PLAYING** first and **QUIT THE GAME** beside it, red once the pointer or the keys are on it, and during a
  song one more line, **This play will not be recorded.** (the game sends a play's results when the play ends). The
  window's own close (the taskbar's) asks the same, so a click by mistake ends nothing. **QUIT THE GAME** ends the game
  within about a second, and the launcher sees it end; meanwhile the game is silent (in a song it also holds still, so
  the song never goes on) and the bar says **Quitting the game…** where its buttons were. Esc and Alt+F4 do nothing: the
  game's own Esc would end it at once, so the game never sees it.
- **In a window** the game keeps its title bar, to move it, and its borders, to size it, with no buttons on the title
  bar: the overlay bar's buttons minimize it, take it to full screen and back, and quit.
- **The menu** comes out from under the bar below its button and the buttons beside it: **BACK TO THE GAME**, **SHOW
  FPS** (the FPS counter on or off for this run), **SOUND ›** and **QUIT THE GAME**, each row a finger's size, and goes
  back up under it. The arrow keys and Enter choose, Esc closes; a click beside the menu or the question closes it too,
  and a press anywhere in the menu is the nearest row's.
- **The sound panel** (the menu's **SOUND**) hangs under the X: the master volume (**MASTER**), the music's and the key
  sounds' (**MUSIC**, **KEYS**: the launcher's **Sound** page's words) and the equalizer's five bands (60 Hz to 12 kHz),
  each a column with its value over a slider and its name under it. A tap on a slider above its knob moves the value a
  step up, below it a step down; a drag moves it from where it was by the length drawn; the wheel moves it a step a
  notch. A tap on a value or a name only chooses its column. Left and Right go along the columns, Up and Down move one a
  step, Enter goes back to the game; Esc, or the panel's title (**‹ Sound**), goes back to the menu. A change is heard at
  once and is the launcher's **Sound** page's too (both keep the same file, `sound.ini` beside `launcher.json`, each
  writing only the values it changed): a value set on the Sound page while the game runs is heard within a second, and
  one set in the game is on the page when you look at it again. During a song the panel holds the song still, so a
  change there is heard when the song goes on.
- **The game holds still** while the menu, the question or the sound panel is open during a song, or while the game is
  minimized in one: the picture stops on the frame it showed, the music on the note it played. Back in the game, 3, 2,
  1 counts down in the middle of the screen over 1.5 s, and then both go on together. The game sees none of the keys
  and clicks that answer them.
- **The FPS counter** (**Screen**, **FPS counter**; off by default) is a small card of the launcher's: FPS on its dark
  name tag, the frames a second large in the launcher's title face, the time of a frame quieter, and the launcher's
  blue line along its foot. It sits in the corner chosen under **Position** (the bottom right by default, in the
  game's bottom right corner under its notes, where the game's own FREE PLAY label stood: openDMT3 leaves that label
  out, as a PC takes no coins). The number and the line are amber in a half second the game falls short of its 60
  frames a second (the game's speed is its frame rate: its notes then fall behind the music until frame pacing catches
  them up). In a top corner it moves down with the bar. Clicks go through it to the game, and it hides while the game
  holds still.
- **A notice** hangs from the top edge for a few seconds when openDMT3 has something to say: `Picture quality lowered
  to keep 60 FPS: now Smooth upscale`, with the step it took
  ([the safety net](#frame-pacing-the-picture-the-fps-counter-and-the-sound-device)). It moves down with the bar, and
  one that comes during a song waits for the song's end, so nothing of the overlay covers the game's groove meter while
  you play.
- **The pointer** over the game is openDMT3's own: a dart with a chrome edge round a blue core, all blue and a little
  smaller while the button is down, sized for the display's scaling (32 pixels at 100 %). With **Controls** set to a
  touch screen the game hides it as before.

Logged in, the game shows your DJ card (your level, icon, plate, plate pattern and comment) and your crew, plays with your
note skin, and the song select shows your best score, max combo and trophy on each chart and the first place on your
server. Choose the card's pictures and comment and the note skin on the site, under **My account**: playing on this PC,
**Play**, **Open my records** opens it.

## The pages

| Page | What it does |
| :--- | :--- |
| **Play** | Who plays, the ready check (what PLAY makes), the last game's stages |
| **Screen** | Full screen or a window and its size, vertical sync, frame pacing, motion clarity (on a display that can run at a whole multiple of 60 Hz from 120 up), the picture's shape and what its bars hold, the FPS counter and its corner, the size the game draws at and its textures, the upscale filter and its sharpness, anti-aliasing, glow, background videos, the picture's brightness, contrast, saturation and gamma, loading ahead, measuring the picture's GPU time, the flip model |
| **Sound** | The master volume, the volumes of the music and of the keysounds (the sound each note plays when you hit it), the equalizer, the output device, who mixes the game's sounds, low latency, and the audio offset for a device that plays late |
| **Controls** | A mouse or a touch screen (the cursor hides on a touch screen) |
| **Game** | The client data in use, with its client, songs and jackets; the song list (**Save the song list...** and, signed in as a server's admin, **Send the song list to this server**); FREE PLAY; the hidden patterns |
| **Online** | The way to play, the players on this PC (and **Admin pages**, this PC's server's admin pages, opened signed in), opening this PC's server to the other PCs on your network |
| **Records** | The chosen player's numbers, the last 12 weeks (a click or a tap on a week, or the arrow keys, says its number), recent plays and best scores |
| **Help** | The checks, what to do when the game closes by itself, putting the files back, a report for an issue, the launcher's log, Repair, Uninstall |
| **Launcher** | Language (**Same as Windows**, English, Korean), playing without this window, updates, the first-start guide again |

The version installed shows beside the logo. Tab moves between the buttons and switches, and Enter or Space presses one.
A setting takes effect at the next PLAY.

## Frame pacing, the picture, the FPS counter and the sound device

The game runs its logic once a frame and holds 60 frames a second itself, so a song's notes move with its frames and its
music with the sound card's clock. On a display faster than 60 Hz, with **Locked to the music** or **Even** (VSync on or
off), a song (and the tutorial and the attract loop's demo) runs a frame each refresh of the display: the notes, the
judgement line and the judging move at its rate (120, 144, 180, 240 Hz, or the display's exact rate such as 119.88) and
a touch is read that often, while the game's animations keep their own pace; the menus, the song select and the results
stay at 60. Where a song cannot run so (a client other than the one openDMT3 was measured on), its judgement line still
moves at the display's refresh between the game's frames (VSync on). **Frame pacing** (**Screen**) chooses whose clock
makes the frames:

| Choice | What it does |
| :--- | :--- |
| **Locked to the music** (the default) | Every frame 16.67 ms by openDMT3's clock (in a song on a faster display, a refresh) and, while a song plays, each frame at its place in the music: after a stall the frames catch up a little at a time, so the notes stay on the music (on a 60 Hz display with VSync, which shows no frame sooner, by leaving a frame unshown now and then, at most one in six) |
| **Even** | Every frame 16.67 ms (in a song on a faster display, a refresh), with no lock to the music |
| **The game's own** | The client's own steps of 17, 17 and 16 ms, every state at 60 |

With VSync on, each frame of a menu waits for the same number of the display's refreshes (four at 240 Hz). **Motion
clarity**'s CRT beam and black frames show the game's 60 frames a second over several refreshes, so where either of
them runs every state stays at 60 (chosen where the display cannot show them, they leave the songs at its rate).
openDMT3 keeps at most one frame waiting for the graphics card, so a touch is not held behind frames already queued. With **Locked to
the music** or **Even**, each frame also starts just in time for its turn instead of at once, so the touch it carries
is read as late as the frame's own work allows.

- **Picture shape** (**Screen**): **Keep** (the default) shows the game's 1280x768 picture in its own 5:3 shape, the
  largest that fits, centered, with bars of the launcher's darkest gray on the two other sides of a screen or window
  of another shape (16:9, 21:9, 16:10, 5:4); **Fill** stretches it to the whole screen. The pointer and a finger reach
  the game pixel under them either way, and the overlay bar, the menu, the question, a notice and the FPS counter
  lie in the picture.
- **Bars** (**Screen**, with **Keep**): what is in those bars: **Dark** (the default), or **Blurred picture**, the game's
  own picture enlarged to cover the screen, blurred and dark. It follows the game slowly, so a flash or the line that
  sweeps the stage hardly shows in it.
- **Drawn at** (**Screen**): **1280×768** (the default) has the game draw its own 1280x768 picture, which the upscale
  filter enlarges; **Screen size** has it draw at its picture's size on the screen (1800x1080 on a 1920x1080 screen,
  3600x2160 on 3840x2160), so the edges of its art and whatever it scales or turns are drawn at the screen's own
  pixels. The upscale filter's rows then leave the page: there is nothing to enlarge.
- **Textures** (**Screen**, with **Screen size**): the game's own pictures (its notes, words and panels), made for
  1280x768: **Original** (the default) is each as it is, enlarged as it is drawn; with **Enlarged 2x** the graphics card
  redraws each at twice its size with Anime4K's small neural network, as the game first draws with it, and the game draws
  with that one. Words and edges come out finer, the more so the larger the screen. Background videos stay as they are.
- **Upscale filter** (**Screen**): how the game's 1280x768 picture is enlarged to the window. **Off** is sharp
  bilinear (each game pixel a block, all of the same width), **Smooth** is bilinear, as the game drew it before,
  **AMD FSR 1** (the default) is AMD FidelityFX Super Resolution 1, **NVIDIA NIS** is NVIDIA Image Scaling, and
  **Anime4K** is Anime4K's small neural network made for drawn art: it draws the picture at twice its size, which is
  then fitted to the window (on a window up to 1.2 times the game's picture it is Smooth).
- **Sharpness** (**Screen**, shown for **AMD FSR 1** and **NVIDIA NIS**): how much those two sharpen, from 0 to 100
  (50 by default).
- **Anti-aliasing** (**Screen**): smooths the game's jagged edges: **Off** (the default); **FXAA**, **SMAA Low**,
  **SMAA Medium**, **SMAA High** or **SMAA Ultra** on the picture the game drew, before it is enlarged (with **Screen
  size**, in that picture); or **SSAA 2x** and **SSAA 4x**, where the game draws twice or four times as many pixels as the
  screen has and openDMT3 brings them down to it: the edges of what turns, slants and scales, and thin lines, come out
  even. The SSAA ones draw at the screen's size and above, so choosing one sets **Drawn at** to **Screen size**, and
  **1280×768** there sets **Anti-aliasing** back to **Off**.
- **Color** (**Screen**): the finished picture's **Brightness**, **Contrast**, **Saturation** and **Gamma**, each from
  -50 to 50 with the game's own picture at 0. **Brightness** is every colour's share of light, half as much to half as
  much again; **Contrast** the distance from the middle grey; **Saturation** at -50 is a grey picture; **Gamma** moves the
  middle tones and leaves black and white where they are. The overlay's bar, menu and notices keep their own colors.
- **FPS counter** (**Screen**, off by default): a small card over the game, the frames a second (white, amber with
  the line under it in a half second short of 60) and the frame's length, updated twice a second; where a song stays
  at 60 while its judgement line moves at the display's refresh, the pictures shown a second beside them (`60 · 240`).
  **SHOW FPS** in the in-game menu turns it on or off for that run; the launcher's choice is how each run starts.
- **Position** (**Screen**, shown while **FPS counter** is on): the counter's corner, **Bottom right** by default
  (the game's bottom right corner, under its notes, where it covers none of the game's own labels); **Top left**,
  **Top right** or **Bottom left** can be chosen instead.
- **Motion clarity** (**Screen**, shown when the main screen can run at a whole multiple of 60 Hz from 120 up at its
  size, such as 120, 180 or 240 Hz, off by default): each frame is shown over its refreshes as a CRT showed it. **CRT
  beam** lights the picture row by row from the top down, as a CRT's beam did, so its lower rows show later in the frame
  (the bottom about 12.5 ms after the top at 240 Hz); **Black frames** lights the whole of it at once for a part of the
  frame. Each pixel stays lit for less of the frame the darker it is, so moving notes smear less, and the picture keeps
  less of its light (half at 120 Hz, 70 % from 240 Hz). It needs VSync on. With either running, the game stays at 60
  frames a second, its songs too; a faster screen shows each of them over more refreshes. The row
  says when Windows keeps it off: a screen set below its highest rate (choose that rate in Windows' display settings),
  or Windows 11's **Dynamic** refresh rate, which gives programs 60 Hz while the monitor runs faster (choose the rate
  itself, 120 Hz say, in place of **Dynamic**). The in-game log names each screen's rate now, its highest and whether it
  is dynamic.
- **Songs** (**Screen**, on Windows): the rate a song runs at in the next game and why, a state, not a choice: the
  main screen's own rate (`240 Hz · this screen's refresh rate`), or 60 for **The game's own** frame pacing, for motion
  clarity where it runs, or for a version of the game openDMT3 has not measured (known after a game). Where Windows'
  display settings would give the songs more, it says so and has one key, **Display settings**, which opens them: a
  screen set below its highest rate at its size (`60 Hz · the screen is set to 60 Hz (up to 144 Hz)`), or Windows 11's
  **Dynamic** refresh rate keeping the monitor's rate from programs.
- **Flip model** (**Screen**, **Advanced**, off by default): in full screen, each frame is handed to Windows instead
  of copied into its own surface (Direct3D 9Ex), the way Windows can show a game as in exclusive full screen and a
  display's variable refresh rate (G-SYNC, FreeSync) can follow the frames.

- **Master**, **Music**, **Keys** (**Sound**, 100 % by default) and the **Equalizer**'s bands (60 Hz, 250 Hz, 1
  kHz, 4 kHz and 12 kHz, each -12 to 12 dB, flat by default): the in-game sound panel has the same and keeps them with
  the page. The music is the game's own volume for a song's music (its settings file's, which it turns into its own
  curve, its gain falling as the square of the value: half the value is 12 dB down): moved in the game it follows that
  curve, so a value set in the panel sounds as the same value set before PLAY; the menus' music is not the game's music
  volume and follows only the master. The game never applied its key sounds' setting: the **Keys** volume is
  openDMT3's own, by the same curve, and a launcher before 0.4.0, whose value had no effect, starts it at 100 %, as loud
  as before. The master and the equalizer act on the whole mix as it goes to Windows, with every **Mixer**, and add no
  delay: at 100 % and flat nothing is touched. A band raised stands over the others: the equalizer takes its curve's
  highest point off the whole mix, so it never plays louder than without it. At 22,050 Hz or less the 12 kHz band has no
  room and is left off. Both keep the values in `sound.ini` beside `launcher.json`: a line is a value's name, `=` and a
  whole number (`master_volume=80`, `eq_1k=-3`); any other line is left as it is, and one naming a value with anything
  else is left out (said in the logs). A change that cannot be written there for a moment (the file read-only, or held
  open by another program) is kept and written at the next chance.
- **Device** (**Sound**): **Windows' default output** (the default), or one of Windows' output devices by name. When
  the chosen device is not connected, the game plays on Windows' default output, and the page says so.
- **Mixer** (**Sound**): who mixes the game's sounds. **DirectSound** (the default) is Windows' own, as the game was
  made for. **OpenAL Soft** mixes them itself and hands its mix to the device on a shorter way (DSOAL and OpenAL Soft,
  which openDMT3 brings); **Exclusive** is OpenAL Soft with the device to itself, so no other program plays on it while
  the game runs. When OpenAL Soft cannot open the device, the game plays through DirectSound, and after the game the
  page says so.
- **Low latency** (**Sound**, on by default; while **Exclusive** has the device, the game's sound does not go through
  Windows' mixing and this does not apply): while the game runs, Windows mixes that device's sound in the shortest
  steps its driver allows: 2.7 ms with Windows' own audio driver, where 10 ms is usual. Every program playing on the device goes in
  those steps too, until the game closes. After a game, the row says the steps its sound went in on the device chosen
  now; a driver that allows nothing shorter keeps its 10 ms.
- **Audio offset** (**Sound**, 0 ms by default, up to 500): a song's notes and their judging are held this many
  milliseconds behind its music, for a device that plays late, such as Bluetooth headphones or a TV's speakers over
  HDMI, with any frame pacing; the song's own sounds stay with its music. The notes reach a new offset over the song's
  first moments (a third of a second for 80 ms, two seconds for 500), moving at three quarters of their pace until
  then.
When the upscale filter or the anti-aliasing chosen makes frames late on this PC's graphics card, the game steps it
down one step at a time (SSAA 4x to 2x to FXAA, SMAA to FXAA, FXAA to off, then AMD FSR 1, NVIDIA NIS or Anime4K to
Smooth) for the rest of the run, says so in a notice at the top of the game (after the song, when it steps during
one), and the launcher's log says which step it took.

**Measure the picture's GPU time** (**Screen**, **Advanced**, off by default) times each step of the picture on the
graphics card while the game runs: the game's own frame, the glass behind the in-game panels, the bars, each
anti-aliasing and upscale pass and the in-game parts, each step's median over ten seconds at a time. When the game
closes, the launcher's log gets one line for each ten seconds, such as
`1920x1080 keep, upscale fsr1, sharpness 50, anti-aliasing off: game 412.0 us, ..., easu 180.2 us, rcas 61.4 us, all
260.3 us (600 frames)`, and **Help**, **Report**, **Save** carries them. The game's own frame there is the graphics
card's time from the last frame shown to openDMT3's first pass, so any wait for the game's own work on the processor
is in it.

DLSS, FSR 2 and later, and XeSS do not apply: they need motion vectors and depth, which the game does not give.

All take effect at the next PLAY.

## Your records

Playing on this PC, **Records** shows the chosen player's numbers, and **Play**, **Open my records** opens the rankings,
the songs and your own page in the browser, signed in as that player. That site is for this PC only and runs while
the launcher does. On another server, the same page reads that server.

The game reports only the stages you clear, at the end of a session: a failed stage is not kept.

## With the other PCs on your network

On the PC that keeps the players, turn on **Online**, **Open this PC's server**. The page lists this PC's addresses on
the network. On each other PC, choose **Another server**, type one of those addresses and sign in with a player made
on the first PC. The server runs while that launcher is open. Windows may ask whether to allow it on private networks:
allow it. To keep a server running without a launcher, see [Running a server](server.md).

This PC's server has admin pages of its own, as any server's ([the admin pages](admin.md)), on this PC only
(`http://127.0.0.1:4731/`, or the next free port). **Online**, **Admin pages** (the Players card's) opens them signed in
as the server's admin. While the server has no admin, the first player made on this PC becomes it the first time the
admin pages open, as a server's first account is its owner's: the launcher says so once on its status line ("NOVA is
now this server's admin.", and `--admin` prints the same line) and writes it in its log. Its admin rights can be given
to another player, or taken, on the admin pages' **Players**.

## The song list for a server

A server takes one thing from the game: the song list, which holds the jackets and the DJ cards too
([what a server takes](client-data.md#what-a-server-takes)). **Game**, **Save the song list...** saves it from your
client data into one file, `opendmt3-song-list.zip` (about 13 MB), in the launcher's own Save dialog (on the desktop
unless you type another path); the server's admin uploads it on the admin pages' **Song list**. Signed in to
another server as its admin (**Online**, **Another server**), **Send the song list to this server** sends it there at
once, asked first. The client data is only read; the file is checked as a server takes it before it is saved.

## Without this window

**Launcher**, **Play without this window**:

- **Desktop shortcut** makes `TECHNIKA 3 (openDMT3)` on the desktop. It gets the game ready and starts it at once,
  with the player and the settings chosen here.
- **Play when Windows starts** does the same at every sign-in to Windows.

Both point at the installed launcher, so they keep working through updates.

## Updates

**Launcher**, **Check for updates** looks for a newer launcher and installs it; the launcher closes and opens again,
and your settings and records stay. A launcher playing on another server updates from that server when it hands
updates out; otherwise from the address it was built with. Without either, the page says so. When the release has a
delta package from the version installed, only what changed is downloaded; when that does not give the signed
package, the dialog says the whole update is downloading instead. The launcher puts in only a package signed by the
openDMT3 project, and checks it before any of it reaches the folder openDMT3 is installed in. The update waits while
the game is open.

## Your client data stays as it is

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/pieces-dark.svg">
    <img alt="Your TECHNIKA 3 client data, with a PC client, is only read by the openDMT3 launcher on your Windows PC. The launcher finds it, sets the picture and the sound, puts your card in, and PLAY starts the game from a folder of openDMT3's own. The launcher signs in to a server for your card; the game logs in there by card and sends the stages you clear. The server is the site and its API on port 4730 (its admin pages a site of their own on port 4731), the game server on port 4725 and one SQLite file of accounts and plays: the one inside the launcher, or one on any PC with Docker or Python" src="images/pieces-light.svg" width="100%">
  </picture>
</p>

PLAY only reads the client data: openDMT3 keeps what it needs to play it in a folder of its own,
`%AppData%\openDMT3\game`, and gives the game those files in place of its own while it runs. What the game writes
as it runs (its rankings, a crash dump) goes there too. So the client data may be in Program Files, on a drive
mounted read only, or on a disc.

| What | Why |
| :--- | :--- |
| A copy of the client, with the libraries it loads from the client data | The copy fills the screen as a borderless window at any Windows scaling, reads the mouse at the right place, and may use 4 GB of memory addresses instead of 2 (a modified PC client gets only the 4 GB, without the screen fit, which is made for the PC client as released); the libraries beside it, so Windows loads the game's own and not another program's of the same name |
| The settings file | No exclusive full screen (it fails on current drivers), your screen and sound choices |
| The operator data (rankings, bookkeeping and the cabinet's settings) | FREE PLAY on: a PC has no coin slot. Taken once from the game: a copy of a cabinet's drives brings the cabinet's own; the rankings the game writes stay here |
| The lists of the songs each stage offers | Shows the patterns the cabinet hid from guests (only with **Show hidden patterns** on) |
| The server address | Points the game at the server you play on (not offline) |
| The card reader library, with the fonts its words use (Pretendard Bold and Regular, DMT3 Wide), DSOAL and OpenAL Soft for the **Mixer**, and their licenses | Gives the game these files, lets the launcher put your card in, and adds the overlay (the overlay bar with the menu and the X, the question, notices, the FPS counter, the pointer), frame pacing, the upscale filter and anti-aliasing, the sound device and its mixer; offline it holds no card, so the game plays with **NO ID CARD** |
| `openDMT3-card.txt` | The card number the launcher puts in while the game runs (not offline) |

When the path of the folder holding the client data has letters this Windows' language cannot give the game, or is
too long for it, the launcher gives the game a short path to the same folder for that run: the folder's own short
(8.3) name when the drive keeps one, else a link of the launcher's in a folder only you may use.

An older openDMT3 changed files of the client data itself and kept the originals in its `backup\` folder. Such client
data plays as it is: the launcher reads the originals from `backup\`. Its card says so, with **Put back...**, and
**Help**, **Game files**, **Put back** puts every original back and removes the files the older openDMT3 added; the
game then starts the way it did before openDMT3. It takes only paths inside the client data's folder from the list in
`backup\`, so client data from someone else cannot make it touch anything outside.

**Help**, **Repair** compares the program's own files with the package the installer left in
`%LocalAppData%\openDMT3\packages\` and puts back any that are missing or changed (a cleaner or an antivirus took one,
a disk fault changed one), with no download. A file of the running launcher is moved aside and replaced; the launcher
then starts again with its one key, **Restart the launcher**. Settings, players, records and the client data are not touched.

## Removing openDMT3

**Help**, **Uninstall** asks first, with two ways on:

- **Remove**: settings, players and records stay on this PC, so a later install picks up where you left off;
- **Remove all**: they go too, with openDMT3's own folder for playing (`%AppData%\openDMT3\game`: the client copy
  PLAY made, its card and settings); the question says how much.

Either way it:

- puts back what an older openDMT3 changed in the client data, as **Help**, **Game files**, **Put back** does, and
  takes its copies and its list out of `backup\`;
- removes the desktop shortcut and playing when Windows starts;
- says so in its last step and closes; the program is gone a few seconds later (the install folder and its line in
  Windows' Settings, Apps), with no window of its own.

Running the installer again and choosing **Uninstall** asks the same and does the same. Removing openDMT3 in Windows'
Settings, Apps does the same, except that it always keeps settings, players and records.
While the game is open its files cannot change: client data an older openDMT3 changed stays as it left it, and a note
in its `backup\` folder (`README-openDMT3.txt`) says which originals to copy back.

Originals that were in `backup\` before openDMT3 first changed the client data stay there, and so do the copies an older
openDMT3 listed there without a mark: nothing can tell them apart from a copy kept by hand, so they are left for you
to delete.

## From the command line

`openDMT3-cmd.exe`, next to the launcher, does the window's jobs and prints what it did; each page's action has its
flag. The launcher's own folder is `%LocalAppData%\openDMT3\current`, so in Windows PowerShell:

```powershell
& "$env:LOCALAPPDATA\openDMT3\current\openDMT3-cmd.exe" --status
```

Several flags in one command run in a fixed order, not the order typed: what it looks at (`--find`, `--inspect`,
`--unpack`, `--sound-devices`), the settings, `--test-server` (which ends the command with its own exit code),
`--status`, `--report`, the song list, `--open-log`, and last one job
(`--play`, `--check`, `--put-back`, `--update`, `--repair`, `--uninstall`, `--records`, `--serve` or `--shortcut`:
one of these a command), as in `--server URL --sign-in ID --play`. While the launcher's window is open, the flags that
change what it keeps are refused, since the window would write its own copy over them; close it first. A flag it does
not know is said, with the list of the ones it does.

| Command | Does |
| :--- | :--- |
| `--version` | Prints the launcher's version |
| `--status` | Prints the client data in use, how this PC plays, the language, the sound's device, mixer and low latency (with what the last game's sound did), and the ready check (exit 0 when PLAY can go) |
| `--find` | Lists the client data found in the usual places, in folders and in archives, each with what its card says (an archive from the list of what is in it, its songs not counted) |
| `--inspect PATH` | Says what a path is (client data in a folder or in an archive, part of it, or nothing of the game's), as its card does; exit 0 when it can be used |
| `--unpack ARCHIVE [--to FOLDER] [--yes]` | Unpacks the client data from an archive, beside it unless `--to`, with its progress; the password comes from standard input when it has one |
| `--sound-devices` | Lists Windows' output devices with their GUIDs, the chosen one marked, as **Sound** offers them |
| `--folder PATH` | Uses the client data in this folder (or up to four levels below it); an archive is unpacked first (beside it unless `--to FOLDER`) |
| `--mode this_pc` / `server` / `offline` | Where logins and records are kept, as **Online** chooses |
| `--server URL` | Connects to another server and plays on it from now on |
| `--sign-in ID [--remember]` | Signs in to that server; the password comes from standard input, or is asked for. A banned account is told the ban's reason, as the window tells it. `--remember` keeps the ID for the next sign-in, as **Remember my ID on this PC** does; without it no ID is kept |
| `--sign-out` | Signs out: the server ends this launcher's sign-in when it answers, and the launcher forgets it |
| `--test-server [URL]` | Tests the connection to a server step by step, as **Online**, **Connection test** does (the server in use without URL, the one `--server` connected to when both are given); the sign-in the launcher keeps is tested only on the server it was made on; exit 0 when every step passed, 2 the address, 3 the site, 4 the game's port, 5 the sign-in |
| `--add-player ID [--dj NAME]` | Makes a player on this PC (the password as for `--sign-in`) |
| `--delete-player ID [--yes]` | Deletes a player on this PC, and their cleared stages (`--remove-player` is the same) |
| `--player ID` / `--player guest` | Who plays on this PC: whose card goes in at PLAY |
| `--language en` / `ko` / `system` | The launcher's language (`system`: the one Windows is shown in) |
| `--guide` | Opens the first-start guide again at the next start of the window |
| `--report [FOLDER]` | Saves a report for an issue (on the desktop when no folder is given) |
| `--save-song-list [FILE]` | Saves the song list for a server, as **Game**, **Save the song list...** does (`opendmt3-song-list.zip` on the desktop when no file is given, in it when a folder is) |
| `--send-song-list` | Sends the song list to the server this launcher is signed in to, as its admin, as **Game**, **Send the song list to this server** does |
| `--open-log` | Shows the launcher's log folder |
| `--play` | Gets the game ready and starts it, as PLAY does |
| `--check` | Prints the ready check |
| `--put-back [--yes]` | Puts back every game file an older openDMT3 changed in the folder in use (`--restore` is the same) |
| `--update [--yes]` | Looks for a newer launcher and installs it (only one signed by the openDMT3 project) |
| `--repair` | Puts back the program's files that are missing or changed, as **Help**, **Repair** does |
| `--uninstall [--delete-data] [--yes]` | Puts the game's files back and uninstalls openDMT3, as **Help**, **Uninstall** does; `--delete-data` deletes settings, players and records too (**Remove all**) |
| `--records [--no-browser]` | Opens the chosen player's records on this PC's site (until Ctrl+C) |
| `--records --text` | Prints the Records page instead |
| `--lan on` / `--lan off` | Opens this PC's server to the other PCs on your network, or not |
| `--serve` | Runs this PC's server without the window, until Ctrl+C |
| `--admin [--no-browser]` | Opens this PC's server's admin pages signed in, as **Online**, **Admin pages** does (until Ctrl+C) |
| `--shortcut` | Makes the desktop shortcut |
| `--autostart on` / `--autostart off` | Plays when Windows starts, or not |
| `--set NAME=VALUE` | Changes a setting (below); several `--set` in one command change several |

The settings `--set` takes, each as its page keeps it:

| Name | Values | The page's choice |
| :--- | :--- | :--- |
| `display_mode` | `fullscreen`, `window` | **Screen**, **Mode** |
| `window_size` | `1280x768`, `1600x960`, `1920x1152`, `2240x1344`, `2560x1536`, `3200x1920`, `3840x2304` | **Screen**, **Window size** |
| `vsync`, `glow`, `videos`, `preload` | `on`, `off` | **Screen**: **VSync**, **Glow**, **Background videos**, **Load ahead** |
| `frame_pacing` | `music`, `even`, `game` | **Screen**, **Frame pacing** |
| `picture_shape` | `keep`, `fill` | **Screen**, **Picture shape** |
| `bars` | `dark`, `blur` | **Screen**, **Bars** (beside a picture that keeps its shape): **Dark**, **Blurred picture** |
| `show_fps` | `on`, `off` | **Screen**, **FPS counter** |
| `fps_position` | `top_left`, `top_right`, `bottom_left`, `bottom_right` | **Screen**, **Position** |
| `render_size` | `game`, `display` | **Screen**, **Drawn at** |
| `textures` | `original`, `2x` | **Screen**, **Textures** (with `render_size` at `display`): **Original**, **Enlarged 2x** |
| `upscale` | `off`, `smooth`, `fsr1`, `nis`, `anime4k` | **Screen**, **Upscale filter** |
| `sharpness` | 0 to 100 | **Screen**, **Sharpness** |
| `antialiasing` | `off`, `fxaa`, `smaa-low`, `smaa-medium`, `smaa-high`, `smaa-ultra`, `ssaa-2x`, `ssaa-4x` (the last two with `render_size` at `display`) | **Screen**, **Anti-aliasing** |
| `brightness`, `contrast`, `saturation`, `gamma` | -50 to 50, 0 the game's own picture | **Screen**, **Color** |
| `pass_times` | `on`, `off` | **Screen**, **Measure the picture's GPU time** |
| `motion_clarity` | `off`, `crt`, `bfi` | **Screen**, **Motion clarity**: **Off**, **CRT beam**, **Black frames** |
| `flip_model` | `on`, `off` | **Screen**, **Flip model** |
| `master_volume`, `music_volume`, `key_volume` | 0 to 100 | **Sound**: the whole mix's, the music's and the notes' volumes |
| `eq_60`, `eq_250`, `eq_1k`, `eq_4k`, `eq_12k` | -12 to 12 | **Sound**, **Equalizer**: each band's gain in dB |
| `sound_device` | `default`, or a GUID from `--sound-devices` | **Sound**, **Device** |
| `low_latency` | `on`, `off` | **Sound**, **Low latency** |
| `sound_path` | `directsound`, `openal`, `openal-exclusive` | **Sound**, **Mixer**: **DirectSound**, **OpenAL Soft**, **Exclusive** |
| `audio_offset` | 0 to 500 | **Sound**, **Audio offset**, in milliseconds |
| `cursor` | `on`, `off` | **Controls**: a mouse (`on`) or a touch screen (`off`) |
| `unlock` | `on`, `off` | **Game**, **Show hidden patterns** |

When something does not work, see [Troubleshooting](troubleshooting.md).
