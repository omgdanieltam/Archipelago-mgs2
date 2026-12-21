// More room in the game's table of loaded files.
//
// Every file an area loads (models, motions, its script; not texture packs) takes a slot in
// one table of 512, found by a hash of its name and type. When the table is full the file is
// dropped without a word. /patch adds 94 models to every area with pickups (client/looks.py),
// and in the larger Plant areas that is too many: Strut B needs 534. What got dropped there
// was the area's own script, which loads last, and the game stopped on its next check
// (int3 at 0xA7A9A, "is there a script to run") as Strut B loaded (owner, 2026-12-20).
//
// The table (0x167E270) is only reached through two functions:
//   0xAE9D0  find: ecx = type << 24 | hash. Returns the slot, or null with the free slot to
//            use in 0x1681270 (null when the table is full, which is the drop).
//   0xAEAC0  empty the table, as an area unloads.
// So we wrap both: a file the table doesn't have is looked for in ours too, and when the
// table is full the free slot offered is one of ours. Callers only use the slot they get, so
// they can't tell the difference. The game's own table still fills first, so an area that
// fits in it never uses ours.

#include "filecache.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <utility>

#include <safetyhook.hpp>

#include "log.hpp"
#include "memory.hpp"

namespace {

struct Slot {
    std::uint32_t id;  // type << 24 | hash, 0 = free; bit 31 = kept between areas
    std::uint32_t pad;
    void* data;
    std::uint32_t used;
    std::uint32_t pad2;
};
static_assert(sizeof(Slot) == 0x18);

constexpr std::uint32_t kIdMask = 0x1FFFFFFF;  // as the game compares them
constexpr std::size_t kExtraSlots = 512;

Slot g_extra[kExtraSlots];
std::size_t g_offered = 0;        // slots of ours given out since the table was last emptied
Slot** g_free_slot = nullptr;     // the game's "free slot to use"
SafetyHookInline g_find_hook, g_clear_hook;

Slot* on_find(std::uint32_t id) {
    if (auto* slot = g_find_hook.call<Slot*>(id)) return slot;
    Slot* free_slot = nullptr;
    for (std::size_t i = 0; i < g_offered; ++i) {
        if ((g_extra[i].id & kIdMask) == id) return &g_extra[i];
        if (!(g_extra[i].id & kIdMask) && !free_slot) free_slot = &g_extra[i];
    }
    if (*g_free_slot) return nullptr;  // the game's own table has room
    if (!free_slot && g_offered < kExtraSlots) {
        if (!g_offered) LOG("file table: the game's 512 slots are full here, using extra ones");
        free_slot = &g_extra[g_offered++];
    }
    *g_free_slot = free_slot;
    return nullptr;
}

void on_clear() {
    g_clear_hook.call<void>();
    if (!g_offered) return;
    const auto files = std::count_if(g_extra, g_extra + g_offered, [](const Slot& s) { return (s.id & kIdMask) != 0; });
    LOG("file table: emptied, %zu extra slot(s) were in use", static_cast<std::size_t>(files));
    std::memset(g_extra, 0, sizeof(g_extra));
    g_offered = 0;
}

// Enabled only once `target` is set: the game may be loading files on its own thread, and our
// functions call the original through it.
bool hook(SafetyHookInline& target, std::uintptr_t address, void* ours, const char* name) {
    auto made = safetyhook::InlineHook::create(reinterpret_cast<void*>(address), ours,
                                               safetyhook::InlineHook::StartDisabled);
    if (!made) {
        LOG("hook FAILED: %s (safetyhook error %d)", name, static_cast<int>(made.error().type));
        return false;
    }
    target = std::move(*made);
    if (const auto enabled = target.enable(); !enabled) {
        LOG("hook FAILED: %s (safetyhook error %d)", name, static_cast<int>(enabled.error().type));
        return false;
    }
    return true;
}

bool bytes_at(std::uintptr_t address, std::initializer_list<std::uint8_t> expected) {
    return std::equal(expected.begin(), expected.end(), reinterpret_cast<const std::uint8_t*>(address));
}

}  // namespace

namespace filecache {

void install() {
    const auto find = mem::scan("48 89 5C 24 08 45 33 DB 44 8B C1 44 8B D1 41 81 E0 FF 01 00 80", "file table find");
    const auto clear = mem::scan("48 8D 0D ?? ?? ?? ?? B8 00 02 00 00 33 D2 66 90 FF C8 89 11 48 8D 49 18 85 C0 7F F4 C3",
                                 "file table empty");
    // find +0x27: lea rbx,[table]; +0x7A: mov [free slot],rax. Both functions must be about
    // the same table.
    if (!find || !clear || !bytes_at(find + 0x27, {0x48, 0x8D, 0x1D}) || !bytes_at(find + 0x7A, {0x48, 0x89, 0x05}) ||
        mem::rip_target(find + 0x27, 3, 7) != mem::rip_target(clear, 3, 7)) {
        LOG("file table: not found as expected, so no extra slots: large areas can crash as they load");
        return;
    }
    g_free_slot = reinterpret_cast<Slot**>(mem::rip_target(find + 0x7A, 3, 7));
    // Emptying first: extra slots must never be handed out without it.
    if (!hook(g_clear_hook, clear, reinterpret_cast<void*>(&on_clear), "file table empty") ||
        !hook(g_find_hook, find, reinterpret_cast<void*>(&on_find), "file table find"))
        return;
    LOG("hooked: file table (%zu extra slots)", kExtraSlots);
}

}  // namespace filecache
