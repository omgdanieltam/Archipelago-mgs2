#pragma once

#include <cstdint>
#include <optional>
#include <string>

// Read-only view of the game's memory, mirroring worlds/mgs2/client/offsets.py.
// Every pointer is re-read on each call: the structs move on area loads.
namespace game {

// RVAs from METAL GEAR SOLID2.exe's base; each holds a pointer (offsets.py).
constexpr std::uintptr_t PLAYER_POINTER_RVA = 0x00949340;  // linkvarbuf / player struct
constexpr std::uintptr_t VARBUF_POINTER_RVA = 0x00949330;  // script varbuf

// Offsets from the dereferenced player struct.
constexpr std::uintptr_t CURRENT_STAGE_OFFSET = 0x2C;      // 4 ASCII bytes, NUL-padded
constexpr std::uintptr_t CURRENT_DIFFICULTY_OFFSET = 0x10; // 10 Very Easy ... 30 Normal ... 60 Euro Extreme

std::uintptr_t module_base();

// nullopt while the game is loading (null pointer) or the read faults.
std::optional<std::string> current_stage();
std::optional<std::uint8_t> current_difficulty();

const char* difficulty_name(std::uint8_t value);

}  // namespace game
