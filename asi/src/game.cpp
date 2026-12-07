#include "game.hpp"

#include <windows.h>

#include <cstring>

namespace {

// Copy `size` bytes from `address`, returning false instead of crashing the game if the
// memory isn't readable. SEH can't share a function with C++ objects that need unwinding,
// hence this small plain helper.
bool safe_read(std::uintptr_t address, void* out, std::size_t size) {
    __try {
        std::memcpy(out, reinterpret_cast<const void*>(address), size);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

std::uintptr_t deref(std::uintptr_t rva) {
    std::uintptr_t pointer = 0;
    if (!safe_read(game::module_base() + rva, &pointer, sizeof(pointer))) return 0;
    return pointer;
}

}  // namespace

namespace game {

std::uintptr_t module_base() {
    // nullptr = the exe that loaded us.
    static const auto base = reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr));
    return base;
}

std::optional<std::string> current_stage() {
    const auto player = deref(PLAYER_POINTER_RVA);
    if (!player) return std::nullopt;
    char raw[5] = {};
    if (!safe_read(player + CURRENT_STAGE_OFFSET, raw, 4)) return std::nullopt;
    return std::string(raw);  // stops at the first NUL
}

std::optional<std::uint8_t> current_difficulty() {
    const auto player = deref(PLAYER_POINTER_RVA);
    if (!player) return std::nullopt;
    std::uint8_t value = 0;
    if (!safe_read(player + CURRENT_DIFFICULTY_OFFSET, &value, 1)) return std::nullopt;
    return value;
}

const char* difficulty_name(std::uint8_t value) {
    switch (value) {
        case 10: return "Very Easy";
        case 20: return "Easy";
        case 30: return "Normal";
        case 40: return "Hard";
        case 50: return "Extreme";
        case 60: return "European Extreme";
        default: return "?";
    }
}

}  // namespace game
