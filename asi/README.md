# MGS2 Archipelago plugin (ASI)

An `.asi` plugin loaded into METAL GEAR SOLID2.exe by Ultimate ASI Loader, which
MGSHDFix installs. Plan and phases: `FEATURE_IDEAS.md` section 4 (in the mgs2-dev
folder).

What it does now. Everything below needs the game patched for Archipelago (`/patch` in the
MGS2 Archipelago Client builds the patched scripts into `plugins\MGS2Archipelago\gcx`). Without them, the
plugin stays out of the way (vanilla mode): the menus are untouched and nothing is drawn,
except a short notice at startup, and a warning while the MGS2 Archipelago Client is running.

- Stage scripts patched in memory as each area loads (`src/scripts.cpp`); the game's files
  are never changed.

- Pickups look like the item they hold (`src/pickups.cpp`): as one spawns, its box, shadow and
  label are swapped for the ones the client gives for its location, if the area has loaded all
  three; otherwise it keeps its own. `/patch` adds the models to every area
  (`worlds/mgs2/client/looks.py`), through list files that MGSHDFix appends to the game's.
- More room for loaded files (`src/filecache.cpp`): the game drops files without a word once an
  area has loaded 512, and the pickup models `/patch` adds take the larger Plant areas past
  that (Strut B crashed as it loaded). The plugin adds 512 more slots.
- New Game menu: the story screen offers only Tanker and Plant (just the one, for a seed with
  one chapter, once the client has connected), and the difficulty screen only Normal
  (`src/menu.cpp`).
- A small status label in the bottom-left, at all times (`src/overlay.cpp`): the client's
  (apworld) version and the plugin's, and whether the client is running and connected,
  and as whom. The client feeds it through named shared memory (`src/link.cpp`, and
  `worlds/mgs2/client/plugin_link.py` on the client side).
- Item messages in the top-left: what you found, sent and received, in Archipelago's
  usual colours. Each shows for 5 s and fades over 1 s, at most 10 lines.
- Writes `MGS2Archipelago.log` next to itself: module base, stage and difficulty changes,
  and hook results.

Settings go in `MGS2Archipelago.ini` next to the `.asi`. A missing file or key means the
default, which is on (1):

```
[menu]
force_normal=1   ; difficulty cursor pinned to Normal
hide_others=1    ; other difficulty rows hidden
chapters_only=1  ; story screen: only the seed's chapters (Tanker and / or Plant)
move_rows=1      ; kept rows moved up into the first slots
skip_dogtags=1   ; skip the "2001 / 2002 DOG TAGS" screen; always 2001
[scripts]
patch=1          ; patch stage scripts in memory (off = always vanilla)
[pickups]
exact_names=1    ; each pickup shows its item's name (needs the client connected)
item_looks=1     ; each pickup looks like its item (needs the client connected)
[grants]
in_frame=1       ; items are applied inside the game's frame (off = the client writes them)
[sound]
enabled=1        ; item-received sound
item_id=0xF2     ; which game sound (SOUND_IDS.md in mgs2-dev lists others)
volume=63        ; 0-63
classes=useful   ; which received items play it: progression | useful (+ progression) | all
[overlay]
status_label=1   ; status label (versions, connection)
item_feed=1      ; item messages, top-left (off: no feed at all)
[feed]           ; which server messages also show in the feed (the client window shows all)
hints_for_you=1        ; hints for your items, in any world
hints_in_your_world=1  ; hints for other players' items in your world (where to go)
goals=1                ; a player completed their goal
release_collect=1      ; a player released or collected
countdown=1            ; !countdown ticks and GO
server=1               ; messages typed in the server console
joins=0                ; players joining / leaving (game clients only, not trackers)
chat=0                 ; chat, long lines split over up to 3 lines
[debug]
dump_text=0      ; save the decrypted .text to MGS2Archipelago_text.bin (development; default off)
```

Dependencies are downloaded by CMake at configure time, pinned: safetyhook (with Zydis),
and stb (`stb_easy_font.h` for the overlay text, `stb_truetype.h` for the menu label's font).

The New Game shortcut label uses **Michroma Regular** (Copyright 2011 The Michroma Project
Authors, SIL Open Font License 1.1), unmodified, in `fonts/` with its licence (`fonts/OFL.txt`).
`src/resources.rc` builds it into the plugin, so players install nothing extra;
`tools/build_apworld.py --asi` puts the licence in the apworld next to the plugin. If the font
can't load, the label falls back to the debug font (the log says why).

## Build

Needs Visual Studio (2022 or 2026, Community or Build Tools) with the "Desktop
development with C++" workload, which includes CMake. VS's CMake isn't on PATH; it lives
under `Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe` in the VS
folder. From the repo root (PowerShell):

```
$cmake = "C:\Program Files\Microsoft Visual Studio\18\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
& $cmake -S asi -B asi/build -G "Visual Studio 18 2026" -A x64
& $cmake --build asi/build --config Release
```

For VS 2022, use generator `"Visual Studio 17 2022"` and its own path.

Output: `asi/build/Release/MGS2Archipelago.asi`.

## Install (for testing)

1. Install MGSHDFix in the game folder and run the game once, to check it works.
2. Copy `MGS2Archipelago.asi` into `<MGS2>\plugins\`, next to `MGSHDFix.asi`.
3. Start the game, go to the title screen, start a new game, then quit.
4. Read `<MGS2>\plugins\MGS2Archipelago.log`.
