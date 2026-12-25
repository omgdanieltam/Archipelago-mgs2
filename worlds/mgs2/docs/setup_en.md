# Metal Gear Solid 2: Sons of Liberty Randomizer Setup Guide

## Required Software

- **Metal Gear Solid 2** from the **Master Collection on Steam** (Windows).
- **[Archipelago](https://github.com/ArchipelagoMW/Archipelago/releases)**, version 0.6.7 or newer.
- **`mgs2.apworld`**, from the [MGS2 apworld releases](https://github.com/omgdanieltam/Archipelago-mgs2/releases).
  The template [`MGS2.yaml`](https://github.com/omgdanieltam/Archipelago-mgs2/releases/latest/download/MGS2.yaml)
  is attached to each release too (see Creating your YAML).
- **[MGSHDFix](https://github.com/ShizCalev/MGSHDFix/releases)**, installed in the MGS2 folder.
  It installs the loader that runs the Archipelago plugin. Use a recent version (tested with
  5.0.4): with one from before June 2026 the randomizer works, but pickups can't show what they
  hold.

You don't need Python or anything else: the MGS2 client, the patcher and the Archipelago plugin
(`MGS2Archipelago.asi`) all come inside `mgs2.apworld` and run from the Archipelago Launcher.
`/patch` installs the plugin for you.

## Installing

1. Install Archipelago.
2. Double-click `mgs2.apworld`. Archipelago installs it into its `custom_worlds` folder. (You can
   also copy the file there yourself.)
3. Install MGSHDFix in the MGS2 folder (follow its instructions), and start MGS2 once to check it
   works.
4. Patch the game (next section). That also installs the Archipelago plugin.

The plugin shows a small status line in the bottom-left corner of the game (versions, and
whether the client is connected), and a feed in the top-left: your item finds and the items
you receive, hints that involve you, goals, releases and collects, `!countdown` and messages
from the server host. Each pickup looks like what it holds, and shows its name, while the client
is connected, and a short sound plays when you receive a progression or useful item from
another player.

These can be adjusted, but you don't have to: see [Optional: plugin settings](#optional-plugin-settings).

## Patching the game (once)

The game's own files are never changed. `/patch` installs the Archipelago plugin
(`plugins\MGS2Archipelago.asi`, next to `MGSHDFix.asi`) and builds patched copies of the game's
stage scripts in the plugin's folder (`plugins\MGS2Archipelago`); the plugin swaps them in as
each area loads.

It also adds the boxes and labels pickups use to every area: the models go in the plugin's folder
(made from your own game files), and each area's folder in `eu\stage` gets two small list files,
`manifest_archipelago.txt` and `bp_assets_archipelago.txt`, next to the game's own. `/unpatch`
removes all of it. Don't delete the plugin's folder by hand, or those lists would name models that
are no longer there: use `/unpatch`.

Install MGSHDFix first (see Installing above), and start the game once so MGSHDFix creates its
settings. `/patch` refuses to run without MGSHDFix: it's what loads the
plugin, so nothing would work without it.

1. **Close MGS2.** The plugin reads its patched scripts when the game starts.
2. In the Archipelago Launcher, open **MGS2 Archipelago Client**.
3. Type `/patch`. The client finds MGS2 through Steam and builds the scripts. If it can't find
   the game, give the folder: `/patch C:\Program Files (x86)\Steam\steamapps\common\MGS2`

The patch is the same for every seed and always covers both chapters, whatever your `chapters`
option says, so you only do this once, not per session or per seed.
Run it again after **updating the MGS2 apworld**: a new version can change the patch or the
plugin, and the client and the game's item feed tell you when it's needed. Game updates and "Verify integrity of
game files" don't undo it. After a game update that
changes the scripts, run `/patch` again: until then, the changed areas play unpatched (the
plugin only patches scripts it recognises). The client warns you when something is missing.

If you patched with an older version of this randomizer (which rewrote the game files),
`/patch` puts the original files back first.

`/patch` also turns on MGSHDFix's **ending skip** (`[Skips] Ending` in `MGSHDFix.settings`), as the
Plant's credits normally can't be skipped. With the ending skip on,
they still play in full, but you can press Start to skip them, like other cutscenes. You can turn it
off again in the MGSHDFix Config Tool.

## Creating your YAML

Download the template,
[`MGS2.yaml`](https://github.com/omgdanieltam/Archipelago-mgs2/releases/latest/download/MGS2.yaml)
(attached to every [release](https://github.com/omgdanieltam/Archipelago-mgs2/releases)), and open it
in a text editor. Set `name` to your slot name (it must be unique among the players in the
multiworld), and choose your options:

```yaml
name: YourSlotName
game: "Metal Gear Solid 2: Sons of Liberty"
"Metal Gear Solid 2: Sons of Liberty":
  progression_balancing: 50
  accessibility: full
  chapters: both   # tanker, plant or both: the chapters in the seed. Finish them all to win
  death_link: false   # true: when you die, everyone with Death Link dies, and the other way round
  chapter_shortcuts: true   # experimental; false: no Plant shortcuts on the New Game story screen
```

- **`chapters`**: which chapters are in the seed. Finish every one of them to win.
  - `tanker`: only the Tanker. The short one, with 51 locations.
  - `plant`: only the Plant, with 211 locations.
  - `both` (the default): the Tanker and the Plant, 262 locations. Finish them in any order.

  A chapter that isn't in the seed has no locations or items, and New Game doesn't offer it.
- **`death_link`**: `true` turns on Death Link. Your deaths (losing all HP, a fall, any game
  over) are sent to everyone else with Death Link on, and theirs kill you. A death you receive
  waits until you're in control (not on the title screen, in a cutscene, on a codec call or in
  a menu), and one that arrives while you're already dead is ignored. See the
  [game info page](en_Metal_Gear_Solid_2_Sons_of_Liberty.md) for details.
- **`chapter_shortcuts`** (on by default, **experimental**): once you've played a major Plant
  story event (Stillman's bomb briefing, Fatman, the Harrier, Vamp) or reached Arsenal Gear, a
  new Plant game can start there from the New Game story screen. It doesn't change the logic or
  the item pool, and does nothing in a Tanker-only seed. See the
  [game info page](en_Metal_Gear_Solid_2_Sons_of_Liberty.md) for details.
- `progression_balancing` and `accessibility` are Archipelago's standard options; the defaults
  are fine.

You can also make a template from the Launcher (**Generate Template Options**), once
`mgs2.apworld` is installed.

Give it to whoever generates the multiworld, or generate it yourself together with the other
players' YAMLs.

## How to play

1. Open **MGS2 Archipelago Client** from the Archipelago Launcher.
2. Connect: type `/connect <address>` (for example `/connect archipelago.gg:12345`) and enter your
   slot name. You can also click the connect link on the room page, which opens the client.
3. Start MGS2 from Steam.
4. Start a **new game on Normal difficulty** (the logic assumes Normal). New Game only offers the
   chapters in your seed. Once you've entered another area, **save**: that links the save to this
   seed.

The client and the game can be started in either order, but **connect before opening New Game**:
until the client has connected, the game doesn't know your seed and shows both chapters. If you
connect while that screen is open, go back and open it again.

### While playing

- **Play both chapters side by side** (with `chapters: both`). The randomizer expects you to play
  the Tanker and the Plant at the same time, switching between them as items come in, rather than
  one after the other. Keep each chapter in its own save. Each save only gets its own chapter's
  items, and the client gives them to whichever chapter you're playing.
- **Pickups show what they hold.** Every item spot in the game is an Archipelago pickup. While
  the client is connected, each one looks like the item it holds: that item's box and label for
  yours, a floating Archipelago logo for another player's. Picking it up shows your item's name, or
  **AP ITEM: <PLAYER>**. See the [game info page](en_Metal_Gear_Solid_2_Sons_of_Liberty.md) for the
  boxes of the cards, Phone and other items MGS2 has no pickup for.
- **AP ITEM (OFFLINE) means you're disconnected.** A pickup that spawned while the client wasn't
  connected (or wasn't running) says **AP ITEM (OFFLINE)** and has the spot's original look. The pickup
  isn't lost: it's sent as soon as you reconnect. Pickups keep the look and name they appeared
  with, so after connecting, go through a door to see the real ones.
- **Your items:** items found in your own world are given to you right away, even while
  disconnected. Items from other players arrive while connected.
- **Ammo before the gun:** if you receive ammo for a weapon you don't have yet, the client holds on
  to it. When you get the weapon, you're given all the ammo collected for it so far.
- **B.D.U. at the start of the Plant:** don't equip it on the dock, before you ride the elevator up:
  the game crashes. Any time after that is fine.
- **Exploring early:** if your keycards let you into Shell 1 Core or onto the Shell 1-2 bridge early,
  you can look around, take the pickups and leave. The story only skips ahead when you find Ames
  with the D. Mic, or walk across the bridge once every control box is destroyed. The game info
  page has the details.
- **Restarting a chapter:** sequence skips are allowed, and a seed may even expect one (the logic
  checks items, not every story event). Skipped checks can't be gone back to in that playthrough,
  so you may sometimes need to start a chapter over to reach them; the game info page lists the
  ones a skip can make you miss. The same goes if you lock yourself out of items. That's safe: a new game in an
  existing room automatically gives you back every item that chapter has received, so you don't
  start from scratch. Spots you already collected don't appear again (except in the area the
  new game starts in), so only the ones you missed are left.
- **Chapter shortcuts (experimental):** once you've played a major Plant story event, the New
  Game story screen gets a **SHORTCUT** row that starts a new Plant game at that point (left /
  right picks between unlocked ones). The client has to be connected. See the game info page.
- **Supplies:** some items the game hands out itself (boss-fight supplies, enemy drops, the
  Arsenal returning your gear) aren't checks. The client says so when you pick one up.
- **Goal:** finish every chapter in your seed: the Tanker, the Plant or both, as set by `chapters`.

### Webhost Room

If the site you use accepts multiworlds with custom worlds, upload the generated multiworld on its
Host Game page, then connect to the address the room page shows (or click its connect link).
Otherwise, host it locally (below).

### Locally hosted room

Host the generated multiworld with the Launcher's **Host** option, then connect to
`localhost:38281` (or the host's address and port, for other players).

## Client commands

| Command | What it does |
|---|---|
| `/patch` | Build the plugin's patched scripts (game closed). Optionally give the MGS2 folder. |
| `/unpatch` | Remove them, so MGS2 plays unpatched (game closed). |
| `/connect <address>` | Connect to an Archipelago server. |
| `/mgs2` | Show what the client sees in the game (stage, save, items processed). |
| `/debug` | Show detail messages (checks, grants, stage changes) in the client window. |

## Optional: plugin settings

**You don't need this file.** Nothing creates it, and the plugin works with its defaults (the
values shown below). Only create `plugins\MGS2Archipelago.ini` (in the MGS2 folder) if you want
to change something, and only list the settings you change: a missing setting keeps its
default. `1` is on, `0` is off:

```ini
[feed]
hints_for_you=1        ; hints for your items, in any world
hints_in_your_world=1  ; hints for other players' items in your world
goals=1                ; a player completed their goal
release_collect=1      ; a player released or collected
countdown=1            ; !countdown
server=1               ; messages from the server host
joins=0                ; players joining and leaving
chat=0                 ; chat
[pickups]
item_looks=1           ; pickups look like the item they hold (0: the spot's original look)
[sound]
classes=useful         ; which received items play the sound: progression | useful | all
```

The client window always shows every message; `[feed]` only chooses what also appears in game.
Restart the game after changing them.

## Switching Rooms

Each save remembers the seed it belongs to. A save from another seed is left alone by the client:
nothing is sent or given, the client and the game's item feed say so, and its pickups say
**INVALID AP SEED**. Start a new game for the new seed (or load a save from it). The patch
doesn't change between seeds.

Normal MGS2 saves (made without the patch) are left alone the same way: their pickups say **INVALID
AP SAVE**. Only a new game started on the patched game becomes an Archipelago save.

## Going back to normal MGS2

With the patched scripts in place, every item spot is an Archipelago pickup. For a normal
playthrough, close the game and run `/unpatch` in the client, which removes the plugin's
patched scripts. Keep Archipelago saves in separate save slots from normal playthroughs.

## Troubleshooting

- **New Game shows both chapters, but the seed has one**: the client wasn't connected when the
  screen opened. Connect, then go back and open New Game again. If it still does, the plugin is from
  an older version: close the game and run `/patch`.
- **Mods**: the randomizer hasn't been tested with any other MGS2 mods. If something goes wrong,
  try without them first.
- **"Couldn't find MGS2 through Steam"**: give the folder, `/patch <folder>`.
- **"MGSHDFix isn't installed"** (`/patch` stops with this too) or **"The Archipelago plugin isn't installed"**: see
  Installing above.
- **"The plugin has no patched scripts yet"** or **"game files are still patched the old
  way"**: close the game, run `/patch`, start it again.
- **"This game needs a new patch"** in the game's item feed, or **"patched scripts are from a
  different version of the MGS2 apworld"** in the client: the apworld was updated since you
  patched. Close the game, run `/patch`, start it again. Until then, checks and items may be
  wrong.
- **The status line in the bottom-left doesn't appear**: the plugin isn't loading. Check that
  MGSHDFix works on its own, and that `MGS2Archipelago.asi` is in the `plugins` folder (`/patch`
  puts it there).
- **`/patch` couldn't install the plugin**: close MGS2 and try again. If it still fails, type
  `/extract_asi`: the client saves `MGS2Archipelago.asi` to a folder and opens it, and you copy
  the file into the `plugins` folder inside the MGS2 folder yourself.
  The plugin's log is `plugins\MGS2Archipelago.log`; include it when reporting a problem.
- **"This save is from another seed"** or **"Not an Archipelago save"** (pickups say **INVALID
  AP SEED** or **INVALID AP SAVE**): the loaded save doesn't belong to this seed, so the client
  leaves it alone. Load a save from this seed, or start a new game.
- **Pickups have the right name but their original look**: MGSHDFix is too old to add the boxes
  and labels (`/patch` says so). Update MGSHDFix, close the game and run `/patch` again. If `/patch`
  said it **couldn't add the pickup looks**, the message gives the reason; everything else still
  works.
- **The client can't attach to the game**: start the Archipelago Launcher as administrator.
- **Logs**: the client's log is in Archipelago's `logs` folder (`MGS2Client_<date>.txt`). Include
  it when reporting a problem.

## Auto-Tracking

Not available yet.
