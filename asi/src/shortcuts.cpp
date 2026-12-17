// Chapter shortcuts: copy the snapshot into varbuf as the shortcut's cutscene stage loads.
//
// Why here (FEATURE_IDEAS.md #7, "Start sequence"): the snapshot must land after the new
// game's own setup (n_title proc 0x7CF0E5 resets the player and clears parts of varbuf)
// and before the cutscene stage's script runs, because those stages decide from memory as
// they load (d046p01's scene branches, d070p09's resume path). The script-load hook is
// exactly between the two (T2/T3 passed, 2026-12-13). The stage is recognised by its
// original script's CRC, so it needs no index entry or patched copy.
//
// The flow: the menu row selects a shortcut (link: selected), so the client puts its
// snapshot in the link; the New Game confirm arms it (link: armed) and sets the note byte
// n_title reads; n_title loads the cutscene stage; here the snapshot is copied, if it is
// the armed shortcut's, for the connected seed, still unlocked. Armed is cleared once used,
// on any refusal, and when the title script loads, so it never reaches a later save load.

#include "shortcuts.hpp"

#include <windows.h>

#include <cstring>
#include <mutex>

#include "game.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"

namespace {

constexpr std::size_t kVarbufSize = 0x1C00;  // what a save holds (tools/mgs2_saves.py)
constexpr std::ptrdiff_t kLoadCounter = 0x4CA;  // player struct: area-load counter
std::mutex g_mutex;

std::uintptr_t field(std::uintptr_t at) {
    if (!mem::readable(at, sizeof(std::uintptr_t))) return 0;
    std::uintptr_t p = 0;
    std::memcpy(&p, reinterpret_cast<const void*>(at), sizeof(p));
    return p;
}

std::uintptr_t varbuf() {
    return field(game::module_base() + game::VARBUF_POINTER_RVA);
}

}  // namespace

namespace shortcuts {

void before_script(std::uint32_t crc, const std::string& stage) {
    std::lock_guard lock(g_mutex);
    const int armed = link::shortcut_armed();
    if (armed < 0) return;
    if (stage == "n_title") {  // back on the title: whatever was armed wasn't taken
        link::set_shortcut_armed(-1);
        LOG("shortcuts: title loaded, shortcut %d disarmed", armed);
        return;
    }
    // A read can be torn by a client write (pickup names go out as a new game starts);
    // retry briefly. The game thread waits a few ms at most, during a stage load.
    link::Snapshot snap;
    bool read = false;
    for (int attempt = 0; attempt < 50 && !read; ++attempt) {
        read = link::shortcut_snapshot(snap);
        if (!read) Sleep(1);
    }
    if (!read) {
        LOG("shortcuts: script %08X loading with shortcut %d armed, but the snapshot block is empty or "
            "unreadable", crc, armed);
        return;
    }
    if (snap.script_crc != crc) return;  // not its stage (yet)

    link::set_shortcut_armed(-1);  // one try, whatever happens below
    std::uint32_t unlocked_seed = 0;
    const auto unlocked = link::shortcuts_unlocked(unlocked_seed);
    const auto seed = link::seed_fingerprint();
    if (snap.bit != armed || !seed || snap.fingerprint != seed || unlocked_seed != seed ||
        !(unlocked >> armed & 1)) {
        LOG("shortcuts: script %08X loading, but shortcut %d isn't ready for the connected seed "
            "(snapshot %d, seed %08X / %08X / %08X, unlocked 0x%X): not applied",
            crc, armed, snap.bit, snap.fingerprint, unlocked_seed, seed, unlocked);
        return;
    }
    const auto base = varbuf();
    if (!base || !mem::readable(base, kVarbufSize)) {
        LOG("shortcuts: varbuf not readable as script %08X loads; shortcut %d not applied", crc, armed);
        return;
    }
    int written = 0, changed = 0;
    for (std::size_t i = 0; i < kVarbufSize; ++i) {
        if (!(snap.mask[i / 8] >> (i % 8) & 1)) continue;
        auto* byte = reinterpret_cast<std::uint8_t*>(base + i);
        if (*byte != snap.image[i]) ++changed;
        *byte = snap.image[i];
        ++written;
    }
    // The area-load counter (player struct, not in the snapshot) must have bit 0x80 set: a
    // pickup stores it in the spot's flag, and the client counts only flags >= 0x80. The
    // new-game setup leaves it at 0, and the first area after a shortcut doesn't bump it
    // ((+1) | 0x80, only when the area differs from varbuf 0x310 / 0x314, which the snapshot
    // copies from a save made there), so every pickup there wrote 0 and no check was sent
    // (2026-12-15). 0x81 is what a normal new game has after its first area load.
    int counter_was = -1, counter_now = -1;
    const auto player = field(game::module_base() + game::PLAYER_POINTER_RVA);
    if (player && mem::readable(player + kLoadCounter, 1)) {
        auto* counter = reinterpret_cast<std::uint8_t*>(player + kLoadCounter);
        counter_was = *counter;
        if (!(*counter & 0x80)) *counter = 0x81;
        counter_now = *counter;
    }
    LOG("shortcuts: script %08X loading: shortcut %d applied (%d bytes, %d changed; story now 0x%X; "
        "area-load counter 0x%X -> 0x%X)", crc, armed, written, changed,
        *reinterpret_cast<const std::uint16_t*>(base + 0x68), counter_was, counter_now);
    if (counter_now < 0) LOG("shortcuts: player struct not readable; the area-load counter wasn't checked");
}

}  // namespace shortcuts
