# Troubleshooting

For players and server owners: what to look at when something does not work. The launcher says what is wrong in its
status line, at the bottom of the window, and the **Play** page shows a ready check: a red line there is what to fix
first. Its log is `%AppData%\openDMT3\logs\launcher.log`; **Help**, **The
launcher's log** opens the folder. **Help**, **Report**, **Save** puts the log and the game's settings in a zip on the
desktop for an issue, with your Windows user name, your sign-in and your card number taken out.

## The installer

- **Windows protected your PC**, for an installer downloaded with a browser: the installer is not signed. **More
  info**, then **Run anyway**.
- **Windows blocks it with no Run anyway**: Smart App Control is on ([Install](install.md#install), step 2).
- **The game is open**: the installer does not go on while a game the launcher started is open. Finish it and close
  the game, then press **Try again**.
- **It failed**: the dialog shows what the setup said, and offers its log.

## The launcher does not find the game

- The guide looks up to four folders below the Desktop, Downloads, Documents and the top of each drive. Anywhere
  else, **Choose a folder...** (the folder holding the client data, or any folder above it) or **Choose an
  archive...**.
- **The cabinet's client: does not work here, the PC client is needed.** The folder has only the cabinet's client,
  which needs the cabinet's security keys.
- **The file with the tutorial is missing**, or **the file with the charts**: the game stops when the tutorial, or a
  song, starts. Copy the client data again, or unpack the archive again. Without the videos or the previews the game
  plays: songs without their videos, the song select without previews.
- **Songs have no charts**: the card says how many of the songs the game offers have none, in any of its modes (a song
  no mode offers is never shown, so the card counts it nowhere); the game stops if one of them starts. When it is the
  first song the game shows, the client data does not play here. Copy the client data again, or unpack the archive
  again.

[The client data](client-data.md#what-a-card-says) has the lines a card says, each with the one thing to do, and
[which client data plays](client-data.md#which-client-data).

## PLAY does not start the game

- **The game is open**: close it first. The launcher makes its copies for the game only while the game is closed.
- **Choose the client data first**, or a red line in the ready check on **Play**: the line says what to fix, with a
  way to its page.
- **Cannot reach** a server: playing on another server, the launcher asks it for your card at every PLAY. Check that
  the server is running and its address on **Online**; or choose **Offline** to play without it.
- **The server no longer takes your sign-in**: its owner set a new password, or disabled the account. Sign in again on
  **Online**.
- **Port 4725 on this PC is taken**: another server runs on this PC. Close it, or play on it as another server.
- **The server's database cannot be opened**: the file with this PC's players and records is damaged. **Play** and
  **Online** say so where the players are listed, and **Open the folder** shows it. Its daily backups are in the
  `backups` folder beside it. To put the newest one back, close the launcher, rename `openDMT3.sqlite` (and
  `openDMT3.sqlite-wal` and `openDMT3.sqlite-shm`, if they are there) to keep them aside, copy the newest
  `opendmt3-backup-…-daily.sqlite` from `backups` next to them, and name the copy `openDMT3.sqlite`.
- **The server's database is from a newer openDMT3**: install the newer launcher again; the file itself is whole.
- **The launcher's settings cannot be read** (`launcher.json` damaged, or empty after a power cut): the window offers
  **Start over**, which keeps the file under another name (`launcher.json.broken-<date>-<time>`) and opens the
  first-start guide; `openDMT3-cmd.exe` keeps it the same way by itself and does its job from a first start's
  settings. A file from a newer launcher is left as it is: install the newer launcher again.

## The game closes by itself

PLAY says **The game closed by itself** when the game wrote a crash dump, or ended with an error within its first half
minute. **Help** lists what to try:

1. Play in a window once (**Screen**). If that works, update the graphics driver.
2. Turn **Background videos** off (**Screen**) if it closes when a song starts.
3. Save a report and attach it to an issue.

## The picture or the mouse

- **Bars on two sides of the picture**: the game's own 5:3 shape is kept (**Screen**, **Picture shape**, **Keep**).
  **Fill** stretches it over the whole screen, and **Bars**, **Blurred picture** puts the game's own picture, blurred and
  dark, in them.
- **The picture is small or blurred**: choose **Full screen** on **Screen**, a borderless window over the main monitor
  at any Windows scaling; **Upscale filter** chooses how the picture is enlarged, and **Drawn at** whether the game
  draws at the screen's size instead (there, **Textures**, **Enlarged 2x** has its words and edges finer).
- **The mouse hits the wrong place**: start the game from the launcher (PLAY, or its desktop shortcut). PLAY starts
  a fixed copy of the client that reads the mouse at the right place; the original client started on its own does not.
- **On a touch screen**: choose **Touch screen** on **Controls**: the pointer hides. The game takes one finger at a
  time.

## No sound

The game plays on the device chosen on **Sound**, **Device**: **Windows' default output** unless you chose another,
and also when the chosen one is not connected (the page says so). Check the volumes on **Sound** too.

## The sound crackles or drops out

**Low latency** on **Sound** has Windows mix the device's sound in its driver's shortest steps while the game runs
(the row says which, after a game). A driver or a busy PC that cannot keep up with them crackles: turn **Low latency**
off, and the game plays in Windows' usual 10 ms steps from the next PLAY. With the **Mixer** on **OpenAL Soft** or
**Exclusive**, choose **DirectSound** to hear whether the mixer is the cause.

## Other programs are silent while the game runs

The **Mixer** on **Exclusive** has the device to itself while the game runs. Choose **OpenAL Soft** or **DirectSound**
on **Sound** to share it.

When another program has the device to itself, the game cannot play on it with any mixer until that program lets it
go. When Windows does not let programs have the device to themselves (the device's **Properties**, **Advanced**, the
exclusive mode boxes), **Exclusive** cannot open it: the game plays through DirectSound, and the **Sound** page says so
after the game.

## The game does not log in

On another server, **Online**, **Test the connection** at the title of **Where you play** (or
`openDMT3-cmd.exe --test-server`) checks each step in turn and says the first one that fails with what to do:

| Step | Checks | When it fails |
| --- | --- | --- |
| Address | The address is one, and its name resolves | Check the name for typos, and that this PC is on the network |
| Site and version | The site answers as an openDMT3 server's does (as **Connect** checks it), and runs this launcher's openDMT3 (same major and minor) | Nothing answers: the server is off, the port is wrong (4730 unless its owner gave another) or a firewall stops it. Something answers that is no site: it may be the game's port (4725) typed for the site's. Another version: update this launcher on **Launcher** (`--update`), or ask the owner to update the server |
| The game's port | The port the site tells (4725 unless its owner set another) takes a TCP connection at one of the name's addresses, IPv4 first (the one the game is given) | Ask the owner to open that TCP port in the server PC's firewall and router |
| Sign-in | The sign-in the launcher keeps is still taken (it is sent only to the server it was made on) | Sign in again (`--sign-in ID` on the command line) |

**Copy the result** copies the steps as text for a message to the server's owner. On the command line the exit code
says the step: 0 every step passed, 2 the address, 3 the site, 4 the game's port, 5 the sign-in.

- **NET** stays red in the game: the game does not reach the server. Playing on this PC, the launcher's server runs
  while the launcher does. On another server, its game port (TCP 4725) must be open on that PC and on the way to it.
- The game shows **NO ID CARD**: offline, or a guest was chosen on **Play**.
- **Membership authentication failed**: the server does not know the card. Its owner may have set a new password or
  disabled the account; PLAY fetches the new card, or asks to sign in again. A server in maintenance refuses every
  card the same way until its admin ends it.

## Records are missing

- The game reports only the stages a player clears, at the end of a session: a failed stage is not kept, and a
  guest's stages are not kept.
- Offline keeps nothing. Records are kept playing on this PC or on another server.
- **Records** and **Open my records** show the player chosen on **Play**.

## The other PCs on your network cannot connect

- The PC that keeps the players turns on **Online**, **Open this PC's server**, and stays open while they play.
- Windows marks a new network as Public, and keeps other PCs out. Set the network to Private (Settings, Network &
  internet), and allow openDMT3 on private networks when Windows asks.
- Type an address exactly as the page lists it, on a PC on the same network (not a guest Wi-Fi).

## The server

**The server's packages** (Windows, Linux or macOS, and their one-line installs): `opendmt3-server repair` checks the
package's files, the data folder and the ports, each problem with its fix; `opendmt3-server status` says whether the
server runs and answers, with its addresses; `opendmt3-server logs` shows the last lines of its log. A start in the
background that fails prints what the server said, which stays in `logs/output.txt` in the data folder.

**Docker**: `./dmt3 doctor` checks Docker, the server's image, the ports and the data folder, each problem with its
fix; `./dmt3 status` shows the container's state, whether the site and the game's port answer, and the site's address;
`./dmt3 logs` shows the server's log.

- **A port is taken by another program**: the server does not start, and names the port. Stop that program, or give
  the server other ports: `opendmt3-server setup --game-port N --web-port N --admin-port N`, or `./dmt3 ports`
  ([Ports](server.md#ports)).
- **No account to sign in with**, in Docker: the page that makes the owner's account shows only to visits from the
  server PC itself, and Docker's network hides them. Make it with `./dmt3 add-player ID --admin`
  ([Players](server.md#players)).
- **Other PCs cannot reach the site or the game**: ports 4730 (the site) and 4725 (the game) must be open on the server
  PC's firewall and on the way to it, and the players need the server PC's own address on the network
  (`./dmt3 setup --address ADDRESS` puts it in the message to send a player).
- **Other PCs cannot reach a server in WSL 2**: in WSL's default networking (NAT), WSL has an address of its own inside
  the PC (`172.x`) that other PCs cannot reach. Set `networkingMode=mirrored` under `[wsl2]` in
  `%UserProfile%\.wslconfig`, run `wsl --shutdown`, then `./dmt3 setup` again. With Docker Desktop, which publishes the
  ports on Windows itself, give Windows' own address on the network instead (`ipconfig` shows it):
  `./dmt3 setup --address 192.168.0.5`.
- **A newer database**: a server refuses a database made by a newer openDMT3, and leaves it alone. Run the newer
  server, or put back a backup.
- **Too many failed sign-ins**: five wrong passwords for one ID hold back that ID at the address they came from for
  a few minutes (the other players behind the same address go on signing in), thirty from one address for any IDs
  hold back the whole address, and ten for one ID within ten minutes hold back that ID from every address but the
  server PC's, until ten minutes after the first of them. Any address can sign in 20 times a minute, right or wrong.
  Behind a proxy, start the server with `--proxy` and the proxy's own address, so the server tells visitors apart.
- **The song list was not imported**: the import says its one line
  ([The client data](client-data.md#what-a-card-says)); the details of a part that could not be read are in
  `catalog.log` in the data folder.

## Putting everything back

PLAY changes nothing in the client data. Client data an older openDMT3 changed: **Help**, **Game files**, **Put back**
(or `openDMT3-cmd.exe --put-back`) puts every original back from its `backup\` folder and removes the files the older
openDMT3 added. **Help**, **Uninstall** does the same, then takes openDMT3 off this PC
([Removing openDMT3](install.md#removing-opendmt3)).

If openDMT3 was removed while the game was open, the note it left in `backup\` (`README-openDMT3.txt`) names each
file to copy back over the one in the client data, and each file to delete.
