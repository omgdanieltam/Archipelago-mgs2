# Metal Gear Solid 2: Sons of Liberty

## Where is the options page?

The [player options page for this game](../player-options) contains all the options you need to
configure and export a config file. MGS2's only game option so far is **Death Link** (`death_link`,
off by default).

## What is Metal Gear Solid 2: Sons of Liberty?

A stealth action game in two chapters. In the **Tanker**, Solid Snake infiltrates a disguised tanker
to photograph a new Metal Gear. In the **Plant**, Raiden infiltrates the Big Shell offshore cleanup
facility to rescue the President. This world supports the **Master Collection** release on PC
(Steam).

## What does randomization do to this game?

Every item spot in both chapters becomes an Archipelago location: picking one up sends a check
instead of giving its usual item. The items you need (weapons, equipment, keycards and supplies)
are shuffled into the multiworld and arrive from wherever they ended up. Both start kits are
empty: what Snake and Raiden normally start with are locations too.

Logic follows the game's own requirements: for example Coolant for the bomb disposal, the PSG1 and
Stinger for Harrier, and keycard levels for locked doors.

## What is the goal?

Finish **both** chapters: the Tanker (after photographing Metal Gear RAY) and the Plant (after the
final battle).

The randomizer expects you to play the two chapters side by side, in separate saves, switching
between them as items arrive, rather than finishing one before starting the other. Items for
either chapter can turn up anywhere in the multiworld, including in the other chapter.

## What items and locations get shuffled?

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
between. For example, it can expect you to reach Shell 1 Core, Harrier or even Arsenal Gear
before fighting Fortune and Fatman.

The game itself doesn't let you go back to an earlier part of the story. Checks you skipped stay
unchecked in that playthrough, and the only way to get them is to **start a new game of that
chapter** and play to them. That's safe: a new game gets back every item the chapter has
received (see below), so only the missed checks are left.

Checks a skip can make you miss:
- Olga's USP
- Pliskin's SOCOM
- Stillman's bomb disposal gifts and the Sensor A / Sensor B spots
- the Shell 1 Core hostage room
- the Fortune and Fatman rewards
- the B.D.U., Phone and keycard given after Fatman
- Ames's rewards
- the President's M.O. Disc, keycard and reward

The story won't move on to the Fortune and Fatman fights without Sensor B, even with the Coolant.
If a seed puts Sensor B late (for example in Arsenal Gear), start a new Plant game once you have
it, and play to those fights.

## Other things to know

- **Shell 1 Core after a sequence skip:** if you skip into Shell 1 Core, leave the area and come
  back in before using the B.D.U., or it won't work properly.
- **Stinger refill in Arsenal Gear:** when the game gives your gear back for the RAY fight, it
  fills your Stinger ammo to its maximum. That's the game's own refill, kept on purpose.

## Which items can be in another player's world?

Any of them. Your keycards, weapons and equipment can be found by other players, and you can find
theirs.

## What does another world's item look like in MGS2?

Every Archipelago pickup in the game keeps its usual look. While the client is connected, it's
named after what it holds: your item's name, or **AP ITEM: <PLAYER>** for another player's. If it
says **AP ITEM (OFFLINE)**, the client wasn't connected when it appeared: the pickup still counts
and is sent when you reconnect. Pickups keep the name they appeared with, so after connecting, go
through a door to see their real names. **INVALID AP SEED** or **INVALID AP SAVE** means the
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

## Known limitations

- Only **Normal** difficulty is supported (the logic assumes it).
- Only the **PC Master Collection** release (Steam, Windows).
- You may sometimes need to restart a chapter, for example after a sequence skip in the story or
  if you lock yourself out of items (see "Can I sequence skip?" above). Your received items are
  given back when you do.
- Not tested with any other MGS2 mods.
