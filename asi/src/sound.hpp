#pragma once

// Item-received sound: plays a game sound effect when the client asks (through the link).
// See sound.cpp.
namespace sound {

// Finds the game's sound-effect function. item_id / volume: the sound played for "item
// received" ([sound] item_id / volume in the INI; 0xF2 by default). class_mask: which
// received items play it, as Archipelago item flags (1 progression, 2 useful, 4 trap);
// the client reads it from the link. 0 = every item.
void install(int item_id, int volume, unsigned class_mask);

// Every frame, from the game's present function (game thread): plays requested sounds.
void on_frame();

}  // namespace sound
