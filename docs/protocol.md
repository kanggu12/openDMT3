# The game's protocol

What TECHNIKA 3's client (the build that runs on a PC) and its server exchange, as openDMT3's server implements it
(`opendmt3/server/`). Everything here was read from how the client builds and reads its messages and checked
against the client itself; where a field's meaning is still a guess, it says so.

## Messages

One TCP connection to the address in the client's network settings (port 4725 by default). A message is:

| Offset | Size | What |
|---|---|---|
| 0 | 1 | Header: which message it is |
| 1 | 7 | Unused (left at zero by the server) |
| 8 | the rest | Body |

There is no length field: each header has one fixed size, known to both sides (`opendmt3/server/messages.py`).
The client drops the connection on a header it does not know. One client message, 0x55, carries its own total size
as a 16-bit value at offset 2.

## The cipher

Every message is encrypted whole, in both directions:

- TEA, 32 rounds, over each 8-byte block (little-endian words). The bytes after the last whole block are XORed
  with the low byte of the first key word plus their place in that tail.
- The 128-bit key is four consecutive words of the standard CRC-32 table (polynomial 0xEDB88320), starting at
  `(state XOR 0x0A030110) mod 252`.
- Each direction has its own state, which moves on after every message: client to server `state * 7 XOR
  0x93783891`, server to client `state * 31 XOR 0xAABBCCDE` (both modulo 2^32).
- Both states start at 0. The handshake request carries a seed that restarts them: the client-to-server state
  becomes the client's step applied to the seed, the server-to-client state the server's step applied to it.

Because blocks are independent, a receiver decrypts the first 8 bytes alone to read the header, and from it the
size of the whole message.

## Connecting

| # | Who | Header | Size | What |
|---|---|---|---|---|
| 1 | server | 0x01 | 14 | Handshake request: the seed (u32 at 8) and two places in the CRC table (u8 at 12, 13), under state 0 |
| 2 | client | 0x02 | 48 | Answer: a machine value (u32 at 8), the two table words asked for (at 12, 16), an 8-byte machine key masked with `(word1 << 7) OR word0` (at 20), the client's version text (20 bytes at 28) |
| 3 | server | 0x03 | 61 | Result: 1 at offset 8 lets the client online (its NET light turns green); a name (20 bytes at 9), a group number (u32 at 29) and a group name (20 bytes at 33) |
| 4 | client | 0x5E | 8 | The client is online |

The server must send nothing between 0x01 and the client's 0x02: the client restarts its states from the seed on
its main thread. After that the client sends 0x0A about every 11 seconds and drops the connection if 0x0B does
not come back within about a minute; the server sends 0x06 (openDMT3 every 10 seconds) and the client answers 0x07.

openDMT3 closes a connection whose 0x02 has not come within 10 seconds, and one that sent no whole message for 90
seconds. One address holds at most 16 connections and sends at most 64 KB a minute over all of them (a new
connection counts as 1 KB of it).

## Logging in

The PC client logs players in by card only (its ID screens are never reached). The card reader
library gives the game a 20-character card number; openDMT3's stand-in (`native/cardreader/`, also its in-game
layer) reads it from a file the launcher writes.

| Who | Header | Size | What |
|---|---|---|---|
| client | 0x60 | 28 | Card login: the card number (20 bytes at 8) |
| server | 0x1E | 8 | Empties the client's list of the player's records (the last player's too) |
| server | 0x5A | 23 | One of the player's records, for the song select: mode (u8 at 8), song (u32 at 9), pattern (u8 at 13), trophy (u8 at 14: 0 none, 1 bronze, 2 silver, 3 gold, 4 all combo), score (u32 at 15), max combo (u32 at 19) |
| server | 0x65 | 166 | The player (below) |
| server | 0x64 | 9 | The result (u8 at 8): 0x07 succeeded; 0x0E failed (the client shows a failed login and tries again) |
| server | 0x66 | 8 | Empties the client's first-place lists (one per mode) |
| server | 0x5F | 39 | One chart's first place, for the song select: mode (u32 at 8, 0 to 4 only), song (u32 at 12), pattern (u8 at 16), score (u32 at 17), DJ name (UTF-16LE, 9 characters, at 21) |

The answer comes in this order: the player's records (0x1E, then a 0x5A per chart), the player (0x65), the result
(0x64), then every chart's first place on the server (0x66, then a 0x5F per chart). An unknown card, a disabled
account's, and every card while the server is in maintenance get the result alone: 0x64 with 0x0E. A card its player
moved off (a new card on the site, or a new password) is an unknown card from then on; the server knows it again by
its hash and counts its tries for the admin. The connection
stays online. The client takes the records
over as it reads 0x65, and shows the DJ card on its success screen. The song select then shows, for the chart under
the cursor, BEST RECORD with its DJ, MY RECORD, MAX COMBO and a trophy on the tile. openDMT3 sends the records of
STAR and POP, the modes the client keeps them for.

0x65, as the client reads it from its body (the message after the 8-byte head):

| Offset | Size | What |
|---|---|---|
| 8 | 4 | The player's number |
| 16 | 4 | Experience: the client shows the level its own table gives it |
| 20 | 18 | The DJ name, UTF-16LE, 9 characters with the closing zero (a name at 12 showed from its fifth character on) |
| 42 | 4 | The icon, by the game's icon table (0 is the no-card silhouette, 1 the basic DJ icon) |
| 46 | 4 | The title plate: the plate's number low (from 32768), a pattern drawn over it high (0 for none), by the game's title tables; a number in neither leaves the "NEED IDCARD" plate |
| 50 | 4 | The comment's letters: 1 white with an outline; 0 draws them clear |
| 54 | 24 | The comment over the plate, UTF-16LE, up to 12 characters |
| 78 | 4 | The note skin: the number of the folders its notes and their judgements are drawn from (0 to 12; a number with no folder crashed the client) |
| 82 | 4 | MAX points, beside the name on the song select |
| 86 | 4 | The crew's number; 0 for none, and the client reads none of the next five |
| 90 | 20 | The crew's name, UTF-16LE, up to 10 characters |
| 114 | 4 | The crew's emblem: its plate low, the pattern over it high, by the game's crew emblem tables |
| 118 | 4 | The crew's points |
| 126 | 4 | The crew's last place, 1 the first: the client shows one to 32 as platinum, to 65 as gold, the rest as silver |
| 130 | 4 | The crew's place before that: the client takes the crew points a session earns from its table by it |
| 134 | 4 | The crew races won |
| 138 | 4 | Above 0: a gift of MAX points, told after the login |
| 142 | 24 | Boosts, the player's own three and the crew's three (10, 15, 20, 25 or 30 per cent) |

openDMT3 sends the experience of the stages cleared (with an admin's change of the level on top), the player's icon,
plate, pattern, comment and note skin (chosen on the site, from the numbers the client data has pictures for), the MAX
points the server keeps for the player (the game's currency; 999999 while an admin made them unlimited), the player's
crew, and zero for the rest. The crew's last place is its place by all its points, the one before by the points it had
before this week; 0 for a crew without points. Each value was checked on the client's screen; Hangul shows in the name,
the comment and a first place's DJ name.
After a login the client asks the server nothing until it plays: songs and patterns come from its own song lists.

## Results

When a session ends the client sends 0x78 (120), 0x79 (16), 0x7A (16), 0x7B (20) and its result together and expects
no answer: 0x6E (155) after STAR and POP, 0x71 (116) after CLUB. 0x79 carries the player's number (u32 at 8) and the MAX
points the session earned (u32 at 12, the client's own count from its table of points per pattern and rank): openDMT3
adds them to the balance of the player logged in on that link, when the number is theirs and a card login's points stay
within 4,000 (eight stages of the table's most, doubled). 0x7A carries the player's experience after the session (u32 at
12): what 0x65 gave and what the session earned, up to the table's last level. openDMT3 counts experience itself, from
the stages it kept by the same table: a row a pattern (1 to 4), a column a rank. CLUB adds each stage's pattern with the
whole set's rank, and counts a set of one long song as four stages. 0x7B carries the crew points the session earned:

| Offset | Size | What |
|---|---|---|
| 8 | 4 | The player's number (from 0x65) |
| 12 | 4 | The crew points the session earned: the client's own count, once a session at its total result, from its table of bonuses by mode |
| 16 | 4 | The crew MAX points the session earned, from its table by chart level and rank |

The client counts them for a player its login named a crew (0x65 at 86 not 0). openDMT3 keeps them when the number is
the logged-in player's and a card login's stay within 100 crew points and 400 crew MAX points (the tables' most with the
client's bonuses, doubled). For a player who was in no crew at the login the client sends two zeros: when they are in one
by the session's end and it kept a stage, openDMT3 adds the bonus the client data's table gives the session's mode, once
a card login, in the same write as the stages. Crew points are credited to the crew the player is in.

STAR's and POP's result, 0x6E:

| Offset | Size | What |
|---|---|---|
| 8 | 4 | The player's number (from 0x65) |
| 12 | 1 | Mode (0 is STAR, 1 POP) |
| 13 | 1 | Whether the last stage was cleared |
| 14 | 47 x 3 | One record per cleared stage; an unused slot has song number 0 |

A stage's record:

| Offset | Size | What |
|---|---|---|
| 0 | 4 | Song number |
| 4 | 1 | Pattern, 1 to 4 |
| 5 | 1 | The trophy: 0 none, 1 bronze, 2 silver, 3 gold, 4 all combo |
| 7 | 4 | The points of the play itself |
| 11 | 4 | The max combo |
| 15 | 2 x 7 | The notes by judgement: none, BREAK, MISS, GOOD, COOL, MAX, MAX during a fever |
| 29 | 1 | Whether it was a PERFECT PLAY |
| 30 | 1 | Whether it was an ALL COMBO |
| 39 | 4 | The FEVER BONUS |
| 43 | 4 | The MAX COMBO BONUS |

The score the result screen shows is the play's points and the two bonuses. The rank is not sent: the client takes it
from its own table, in STAR by the judgements' whole per cent (a MAX 100, a COOL 90, a GOOD 85: 99, 98, 95, 90, 85, 80 and
70 for S++, S+, S, A++, A+, A and B, C below), in POP by the score (295,000, 290,000, 285,000, 280,000, 270,000, 260,000 and
220,000).

CLUB's, 0x71, is one result for the whole DJ set:

| Offset | Size | What |
|---|---|---|
| 8 | 4 | The player's number |
| 12 | 4 | The set's number |
| 16 | 2 x 7 | The judgements, always 0 |
| 38 | 4 | How many stages the set had |
| 42 | 1 | Whether it was an ALL COMBO |
| 43 | 1 | Whether it was a PERFECT PLAY |
| 44 | 4 x 4 | The stages' songs |
| 60 | 1 x 4 | The stages' patterns |
| 64 | 4 x 4 | The stages' points |
| 80 | 4 x 4 | The stages' FEVER BONUS |
| 96 | 4 x 4 | The stages' MAX COMBO BONUS |
| 112 | 4 | The max combo |

The set's score is all its stages' points and bonuses, its rank POP's by a quarter of that. A set that was not cleared
comes with its scores 0.

openDMT3 keeps the bytes as sent beside the fields it reads, a CLUB set as one play. It keeps a result only when the
client can have sent it: its mode (STAR or POP in 0x6E), patterns from 1 to 4, a set's number the client's table can
have, and, when the server has a song list, songs of it. It keeps at most 8 stages for one card login: a credit's results
come once, and how many stages a credit holds is not known, so the cap is a structural one with room to spare. The score
is kept as sent; no maximum is known. With a song list, only its songs go out in 0x5A and 0x5F.

CREW RACE and CREW CHALLENGE keep no plays: each ends with one result for the whole session, and the lists they offer
come from the server.

## CREW RACE and CREW CHALLENGE

Both modes play three of POP's charts. A race is against three stages someone played before: the client is sent how
many notes of each were judged how, and plays them beside the player's own. A mission is three stages with something to
reach in them. Without the messages below both modes say there is nothing to play.

What the server sends, every message in a size of its own and text in UTF-16LE closed with a zero:

| Header | Size | When | What |
|---|---|---|---|
| 0x7E | 2536 | Once online | A set of missions: its number (8), its title (12, 255 characters), the level it needs (524), its small and its large picture by the client's tables (528, 532), its words (536) |
| 0x7D | 656 | Once online | A mission: its number (8), its title (12, 255 characters), then its three stages' songs (524, u32 each), speeds (536, u32), patterns (548, u16) and effects (554, 4 x i16 each: random, fade, blink, direction; -1 for none); what it needs (580: MAX, COOL, GOOD, MISS and BREAK, each at least and at most; 620 the max combo, 624 the score, 628 an ALL COMBO, 629 a PERFECT PLAY; 0 asks nothing); what the first clear and each after it earn (632: MAX points, crew MAX points, twice); the gift of the first clear (648, 652: its kind and number; -1 twice for none) |
| 0x7F | 805 | Once online | A mission in a set of CHALLENGE MISSION: new (8), the mission's number (9 and 13), its set (17), its place in it from 1 (21) |
| 0x81 | 805 | Once online | The same in a set of SPECIAL MISSION, with its first and last moment as text (25 and 285, `2026-12-01 00:00:00`) |
| 0x80 | 805 | Once online | A crew mission: new (8), its number (9 and 13), how many of the crew clear it (17) |
| 0x8E | 16 | Once online | What all the crew missions together bring: on what (8: 1 experience, 2 MAX points, 3 the gauge), by how many per cent (12) |
| 0x20 | 224 | At a card login | A crew to race: its number in the results (8), the crew's own (12), its name (16, 10 characters), emblem (36), points (40), last place and the one before (44, 48); its DJ's experience (52), races won (56), name (60, 9), icon (78), title (82) and comment (86, 12); the three stages (110) |
| 0x21 | 184 | At a card login | A member of the player's own crew to race: their number (8), name (12), icon (30), title (34), comment (38), experience (62), races won (66); the three stages (70) |
| 0x76 | 24 | At a card login | How the crew did against a crew before: its number (8), races won and lost (12, 16), the share won (20, a float) |
| 0x77 | 24 | At a card login | How the player did against a member: their number (8), won and lost (12, 16), whether more were won (20) |
| 0x8C | 63 | At a card login | A mission the player cleared before: a number for this result (8), the player's (12), the kind (16), the mission's (17), the judgements in the order MAX, COOL, GOOD, MISS, BREAK (21), a PERFECT PLAY and an ALL COMBO (41, 42), the FEVER BONUS, the MAX COMBO BONUS, the rank, the points and the max combo (43) |
| 0x8D | 136 | At a card login | One of the crew who cleared a crew mission: a number (8), the mission's (12), the DJ's name (20, 18 characters) and comment (56, 40) |

A race's three stages are the songs (3 x u32), the patterns and the speeds (3 x u8 each), the seven judgements of each
(7 x u32, in 0x6E's order) and the four effects of each (4 x i8).

What the client does with them, each seen on its screen:

- The crews and the missions stay while the link lasts. A new number is added to the lists while online, a number sent
  before keeps what it was, and nothing takes one away but a new link. So openDMT3 sends what is new at the next login, and
  lets a cabinet nobody has played on for ten minutes go when something it was sent has changed or is over: it is back by
  itself about four seconds later, with nothing on its screen, and is sent everything anew.
- The client does not look at a special mission's days: one that is over or still to come is listed all the same, so
  openDMT3 sends those of today alone. A 0x81 without its days closes the client as the special missions are opened.
- A set's words of 255 characters or more close the client as its missions are opened. Two lines of about 50 letters are
  shown, broken at spaces; a title has room for 24 letters or 14 of Hangul and runs on past its box. openDMT3 takes no more.
- A set's missions open one after another: the one after the last that 0x8C gave as cleared, the rest locked.
- A set's pictures have no bound in the client. With a number its own tables lack it closes: for the small one as the list
  opens, for the large one as a mission of the set starts. Pictures 1 to 10 are in every client data, 11 and 12 in an
  update's alone, so openDMT3 sends 1 to 10.
- The crew missions are one page of five, and each shows three of what it needs.
- The first 0x8E of a link is the one shown, over the crew missions, also when it says 0 per cent. It is words alone: the
  client adds nothing for it.
- A player in no crew has CREW MATCH, CHALLENGE MISSION and SPECIAL MISSION, a guest CREW MATCH alone.

At the end the client sends 0x78 with the mode (u32 at 24: 3 is CREW RACE, 4 CREW CHALLENGE), then 0x79, 0x7A and 0x7B as
after every session, and its result:

| Header | Size | What |
|---|---|---|
| 0x73 | 49 | A race against a crew: the player's number (8), the opponent's as 0x20 gave it (12), the player's three scores (16) and the opponent's (28) without the bonus, the two bonuses (40, 44), whether the player won (48). A race that failed on the way sends none |
| 0x72 | 49 | The same against a member of the crew |
| 0x82 | 72 | A mission whose three stages were cleared, **also when what it needs was not reached**: the number of the result 0x8C gave (8, 0 for none), the player's (12), the crew's (16), the kind (20: 7 a crew mission, 9 a challenge, 10 a special one), the mission's (24), the judgements in the order MAX, GOOD, COOL, MISS, BREAK (28), a PERFECT PLAY and an ALL COMBO (48, 49), the FEVER BONUS, the MAX COMBO BONUS, the rank, the points and the max combo (52) |

Before 0x82 the client sends 0x7C (20), the mission's gift by its kind and number (12, 16; -1 twice without one).
openDMT3's missions have none. 0x79 and 0x7B then have
what the mission earned in them, the first time or again; with the needs not reached they are 0.

openDMT3 keeps a race when the opponent was on the list this login was sent, and a mission when it was on the link's, of
that kind, and the result has what it needs: a number at least or at most counts as reached when it is equal, and the
score is the points with both bonuses. It takes the experience of these sessions from 0x7A (what it has above the one
0x65 gave), within 200 for a card login, since they keep no stages to count it from; a login keeps at most three results
of them. The bonus of the crew missions a crew finished this week is added to its members' MAX points by the server.

The opponents are every player's own best POP session of three cleared stages; the crews the client data brings for this
mode fill the list up while a server has few of its own. The effects of a raced stage are on the player's notes too.

## Everything the client registers

The server-to-client headers the client accepts, with their sizes, and the client-to-server ones it sends, are the
`TO_CLIENT` and `TO_SERVER` tables in `opendmt3/server/messages.py`. A header without a handler is named in the
server's log once per connection, and with `--verbose` every one is logged with its first bytes, which is how new
ones get worked out; the login messages (0x60, 0x61 and 0x62, which carry a card number or a password's digest) never
show their bytes, there or on the admin's log page. Until the handshake has let a client online, the server reads
nothing but its 0x02.
