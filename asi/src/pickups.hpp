#pragma once

#include <string>

// Exact pickup names: each Archipelago marker shows its own location's name, set as the
// pickup spawns. See pickups.cpp.
namespace pickups {

// Hooks the item pickup actor's setup. Call once the game's code is decrypted
// (Archipelago mode only: the markers come from the patched scripts).
void install();

// Item looks: each marker wears the box and label of the item it holds.
void install_looks();

// A patched stage script is about to load (game thread, before any of it runs): marks the
// connected seed's already-checked spots of that chapter collected, so they don't spawn.
void before_stage(const std::string& stage);

}  // namespace pickups
