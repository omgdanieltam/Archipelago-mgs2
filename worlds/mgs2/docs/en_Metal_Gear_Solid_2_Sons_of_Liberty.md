# Metal Gear Solid 2: Sons of Liberty

## Where is the options page?

The [player options page for this game](../player-options) contains all the options you need to
configure and export a config file. MGS2's game options are **Chapters** (`chapters`: `tanker`,
`plant` or `both`, the default), **Death Link** (`death_link`, off by default) and **Chapter
Shortcuts** (`chapter_shortcuts`, on by default, **experimental**).

## What is Metal Gear Solid 2: Sons of Liberty?

A stealth action game in two chapters. In the **Tanker**, Solid Snake infiltrates a disguised tanker
to photograph a new Metal Gear. In the **Plant**, Raiden infiltrates the Big Shell offshore cleanup
facility to rescue the President. This world supports the **Master Collection** release on PC
(Steam).

## What does randomization do to this game?

Every item spot in the chapters you play (the Tanker, the Plant or both) becomes an Archipelago
location: picking one up sends a check instead of giving its usual item. The items you need (weapons, equipment, keycards and supplies)
are shuffled into the multiworld and arrive from wherever they ended up. The start kits are
empty: what Snake and Raiden normally start with are locations too.

Logic follows the game's own requirements: for example Coolant for the bomb disposal, the PSG1 and
Stinger for Harrier, and keycard levels for locked doors.

## What is the goal?

Finish every chapter in your seed. The `chapters` option chooses which ones those are:

| `chapters` | What you play | To win | Locations |
|---|---|---|---|
| `tanker` | only the Tanker | finish the Tanker | 51 |
| `plant` | only the Plant | finish the Plant | 211 |
| `both` (default) | the Tanker and the Plant | finish both, in any order | 262 |

The Tanker is finished after photographing Metal Gear RAY, the Plant after the final battle.

With one chapter, the other one's locations and items aren't in the seed at all, and the New Game
story screen only offers the chapter you're playing (see below).

With both, the randomizer expects you to play the two chapters side by side, in separate saves,
switching between them as items arrive, rather than finishing one before starting the other. Items
for either chapter can turn up anywhere in the multiworld, including in the other chapter.

### What the New Game screen offers

The game learns your seed's chapters from the client, so **connect the client before opening New
Game**. Until it has connected, both chapters are shown. If you connect while the story screen is
already open, go back and open New Game again. Starting a chapter that isn't in your seed does no
harm, but it has no checks or items for you.

## What items and locations get shuffled?

This is the full list, for a seed with both chapters. With one chapter, only that chapter's part
applies.

**Items:** the weapons, ammo, equipment and supplies of both chapters (boxes, goggles, sensors,
Coolant, Directional Microphone, B.D.U., suppressors and so on), and **Progressive Cards** for the
Plant's keycard levels. Each Progressive Card raises your card level by one, and all five are in
the pool. The KL bridge scene (the way on to Strut L) only starts once you have all five.

**Locations:**
- every item pickup spot in the Tanker and the Plant;
- the start kits (Snake's M9, Camera, Cigarettes and A.P. Sensor; Raiden's A.P. Sensor and Binoculars);
- items characters give you (Olga's USP, Pliskin's SOCOM, Stillman's gifts, the B.D.U., Phone,
  M.O. Disc and keycards);
- one reward per boss or major story event: Olga, the Guard Rush, Fortune, Fatman, Ames, Harrier,
  Vamp, Vamp at Strut L, the President, RAY. A boss reward is only sent when you actually beat
  the boss (or meet Ames / the President), not when the story skips past it;
- completing each chapter.

Every check is listed by area, in story order, in the
[check list](../checklist/mgs2_location_catalog.md), with a box to tick for each one.

A few spots only exist at one point in the story and can be missed for good. Those only ever hold
filler items.

Items the game hands out by itself aren't locations: boss-fight supplies and their resupplies,
enemy drops, refills, and your gear returned in Arsenal Gear. The top-left item feed says so when
you pick one up.

## What route should I take?

Each chapter is meant to be played in its usual story order. Items unlock what you can reach
(keycards open doors, the Coolant starts the bomb disposal and so on), but the story itself still
moves on in the same order:

- **Tanker:** Navigational Deck (Olga), Deck 2 (guard rush), then the holds, to photograph Metal Gear RAY.
- **Plant:** Strut B (Pliskin), then the struts (Stillman and the bomb disposal), back to the Sea
  Dock (Fortune), Strut E Heliport (Fatman), Shell 1 Core (Ames), the Shell 1-2 bridge
  (Harrier), Shell 2 Core (the President), the filtration chambers (Vamp), Shell 2 Core with
  Emma, the KL bridge and Strut L (Vamp again), then Arsenal Gear (RAY and Solidus).

You can't leave Arsenal Gear once you're in, so check your missing items before going.

## Can I sequence skip? Will the game expect me to?

Yes to both. Sequence skips are allowed, and the logic doesn't stop a seed from expecting one.
The logic only checks for items (keycards, weapons, equipment), not for every story event in
between. For example, it can expect you to reach Ames, the Harrier or even Arsenal Gear
before fighting Fortune and Fatman.

### What triggers a skip in Shell 1?

**Exploring doesn't.** If your keycards let you in early, you can look around Shell 1, pick things up
and leave again, and the story stays where it was. It only skips ahead when you do one of these:

| What you do | The story skips to | Checks you miss if you haven't done them yet |
|---|---|---|
| Walk up to the dining room in Strut C, or enter Strut C from Strut D | Stillman | Pliskin's gift (it only ever holds filler) |
| Find **Ames** in the hostage room with the D. Mic | Ames | Stillman's gifts, the Sensor A / Sensor B spots, the Fortune and Fatman rewards, and the B.D.U., Phone and keycard given after Fatman |
| Destroy **every** control box on the Shell 1-2 bridge, then **walk across** | the Harrier fight | all of the above, and Ames's rewards |

So these are safe to do early:
- **Shell 1 Core:** explore every floor, scan a guard's eye to open the hostage room, and take the
  pickups inside. Just don't use the D. Mic on Ames yet.
- **The Shell 1-2 bridge:** walk in, destroy the control boxes and leave again. Just don't walk across
  once they're all destroyed.

In Strut C, the pantry's Level 1 door stays locked until you've met Stillman.

### What if I skipped something?

The game itself doesn't let you go back to an earlier part of the story. Checks you skipped stay
unchecked in that playthrough, and the only way to get them is to **start a new game of that
chapter** and play to them. That's safe: a new game gets back every item the chapter has
received (see below), so only the missed checks are left.

There are two skips outside Shell 1 as well:
- **Tanker:** if you already have the USP, you can head straight for the holds without fighting Olga.
  That skips Olga's USP and the reward for beating her.
- **Shell 2:** with a Level 4 card, you can go on to Vamp before meeting the President. That skips the
  President's M.O. Disc, keycard and reward.

The story won't move on to the Fortune and Fatman fights without Sensor B, even with the Coolant.
If a seed puts Sensor B late (for example in Arsenal Gear), start a new Plant game once you have
it, and play to those fights.

## Other things to know

- **Shell 2 Core has two versions:** the game uses one map for your first visit and a different one
  once you're with Emma. They look alike, but the pickups are in different spots, and each version has its
  own checks. In the check list and the tracker, **Shell 2 Core** is the first visit and **Shell 2
  Core with Emma** is the return. Collect what you can on the first visit, because those spots
  aren't there when you come back with Emma. If you missed some, start a new Plant game (the
  **Shell 2: Start** shortcut gets you close).
- **The KL bridge works the same way:** **KL Connecting Bridge** is the first trip and **KL Connecting
  Bridge with Emma** is the second, each with its own checks.
- **Stinger refill in Arsenal Gear:** when the game gives your gear back for the RAY fight, it
  fills your Stinger ammo to its maximum. That's the game's own refill, kept on purpose.

## Which items can be in another player's world?

Any of them. Your keycards, weapons and equipment can be found by other players, and you can find
theirs.

## What does another world's item look like in MGS2?

While the client is connected, every pickup looks like what it holds:

- **Another player's item** is a floating **Archipelago logo**, with no box.
- **Your own item** is in the box the game uses for it, with its label: a Ration, an M4 case, SOCOM
  ammo and so on. The few items MGS2 never leaves lying around have their own labelled boxes:

| Item | Looks like |
|---|---|
| Progressive Card | dark blue box, CARD |
| M.O. Disc | grey box, M.O. DISC |
| Phone | grey case, PHONE |
| B.D.U. | small brown box, B.D.U. |
| Binoculars | small brown box, BINOCULARS |
| HF Blade | weapon case, HF BLADE |

A pickup shows the item, not which chapter it's for: an M9 Ammo box in the Tanker can hold the
Plant's. The name you see when you take it says which.

Each pickup is also named after what it holds: your item's name, or **AP ITEM: <PLAYER>** for
another player's. If it says **AP ITEM (OFFLINE)** and has the spot's original look, the client
wasn't connected when it appeared: the pickup still counts and is sent when you reconnect. Pickups
keep the look and name they appeared with, so after connecting, go through a door to see the real
ones. **INVALID AP SEED** or **INVALID AP SAVE** means the
loaded save isn't one of this seed's, so nothing in it counts: load this seed's save, or start a new
game.

The top-left item feed shows what you found and received. Picking up something you'd already
collected (for example after a Continue, or on an older save) says **Already collected ... - not
granted again**, and beating a boss again does the same for its reward.

## When the player receives an item, what happens?

It's added to your inventory straight away. Items found in your own world are given the moment you
pick them up, even while disconnected. Some details:

- The Tanker and the Plant are separate saves, and each one only receives its own chapter's
  items. The other chapter's items wait for that save.
- Ammo for a gun you don't have yet is held. When you get the gun, you're given all the ammo
  collected for it so far.
- During Arsenal Gear, while your gear is taken from you, received items wait until you get it
  back.
- Starting a new game of either chapter in an existing room gives you every item for that chapter
  received so far, so restarting doesn't set you back.
- Loading an older save gives it every item it's missing (received after it was made, or found in
  another save), and the item feed says how many. Nothing is given twice.
- Gun ammo stops at 300; Rations, Bandages, Pentazemin and Cold Medicine at 50.

## How does Death Link work?

With `death_link: true`, any death sends a Death Link to everyone else who has it on: losing all
your HP, a fall, or any other game over, whether you then pick Continue or Exit. A death you
receive kills you, even with a Ration equipped, and the item feed in the top-left corner says who
it came from. If you're on the title screen, in a cutscene, on a codec call or in a menu, it waits
until you're back in control. Only one death waits at a time, and a death that arrives while you're
already dead (dying or on the game over screen) is ignored, so you never come back to a chain of
game overs.

## What does the in-game feed show?

The feed in the top-left corner shows:

- the items you find and the items you receive;
- hints that involve you: where your items are (in any world), and other players' items that
  are in your world. Hints already found aren't shown, and asking the server to repeat your
  hints doesn't show them twice;
- players completing their goal (including "You completed your goal!"), releases and collects;
- `!countdown`, and messages typed by the server host.

Players joining and leaving, and chat, are off by default. Each of these can be turned on or
off in the plugin's settings file (see the setup guide). The client window always shows
everything.

## How do chapter shortcuts work? (experimental)

Chapter shortcuts are **experimental**: they've been played through, but expect rough edges. If
one misbehaves, a normal new Plant game always works, and please report it with your client log
and `plugins\MGS2Archipelago.log`.

With `chapter_shortcuts: true` (the default), the Plant has five shortcuts. They don't apply to a
Tanker-only seed (`chapters: tanker`).

| Shortcut | Starts | Unlocks with |
|---|---|---|
| Shell 1: Bomb Defusal | after Stillman's briefing | any of Stillman's gifts (Coolant, Sensor A, card) |
| Shell 1: Core | after defeating Fatman, at the Strut E heliport | the Phone or B.D.U. given after Fatman |
| Shell 2: Start | after defeating the Harrier | the Harrier's reward |
| Shell 2: Emma Escort | after defeating Vamp, before meeting Emma | Vamp's reward |
| Arsenal Gear | at the Arsenal | a save of this seed reaching the Arsenal |

Each unlocks once you've actually played that event (skipping past it with a sequence break
unlocks nothing), and stays unlocked for the seed. It's kept on the Archipelago server, so it
works on any computer. The client says "Chapter shortcut unlocked: ..." when one unlocks.

On the New Game story screen, an extra row, **SHORTCUT**, appears under the chapters once
something is unlocked. With more than one unlocked, press left / right on it to pick one, then
confirm and choose the difficulty (Normal) as usual. The scene of that moment plays and you
continue from there as a new Plant game. It's meant for going back to spots you missed without
replaying the whole Plant.

- The client has to be running and connected to the seed: shortcuts are never offered for
  another seed, or offline.
- Your items are given back as with any new game, and spots you've already checked stay
  collected. Other pickups (ammo, rations, claymores) are all back, as on a fresh start.
- Arsenal Gear starts with your gear taken, as in the story; it's all given back (with any
  items received meanwhile) when the game returns it.
- Only the Plant has shortcuts.
- Seeds in progress unlock the points whose boss or story rewards you've already checked as
  soon as you connect; Arsenal Gear unlocks once a save gets there.

## Known limitations

- **Don't equip the B.D.U. at the very start of the Plant: the game crashes.** This only happens on the
  dock, before you ride the elevator up. Any time after that is fine.
- Only **Normal** difficulty is supported (the logic assumes it).
- Only the **PC Master Collection** release (Steam, Windows).
- You may sometimes need to restart a chapter, for example after a sequence skip in the story or
  if you lock yourself out of items (see "Can I sequence skip?" above). Your received items are
  given back when you do.
- Not tested with any other MGS2 mods.
