// Exact pickup names (replaces the client guessing a marker from the player's position).
//
// The item pickup actor's setup (RVA 0x2B85D0, the .chara(0x9AFF54, ...) actor every award
// proc spawns) reads its script parameters into the actor:
//   +0x5C   i32  item number ('i'); 28 = Razor, which only our markers give
//   +0xA8   ptr  pickup callback block ('x')
//   +0x258  ptr  name override ('g'): the pickup message (0x2B9F85, drawn every frame)
//                shows this text instead of the item-name table entry when non-empty
// A marker's callback starts with varbuf[flag] = <area-load counter> (gcxpatch.marker_proc),
// encoded 22 00 <flag hi> <flag lo> C2 C1, so the location flag can be read from it.
//
// Hooked where the setup stores the callback (mov [rbx+0A8h],rax: rbx = actor, rax =
// callback). If the client has given a name for that flag (link::pickup_name, only while
// linked), +0x258 points at it, so each pickup carries its own name from the moment it
// spawns, and pickup messages already on screen keep theirs. Not connected (no name for
// the flag), it says kOfflineName instead of the game's "RAZOR", which used to be the
// "not connected" signal (user's request, 2026-12-03). A pickup keeps the name it spawned
// with, so one that spawned offline says so until the area reloads.
//
// The save itself decides first (read as the pickup spawns, so it's right from the first
// area, before the client has seen the save): a normal MGS2 save (no seed fingerprint and
// no Archipelago save mark, ap_patch.AP_SAVE_MARK) says kVanillaName, and another seed's
// save (a fingerprint that isn't the connected seed's) kOtherSeedName, whatever names the
// client has published. The client leaves both alone.
//
// Already-checked spots (before_stage): as a patched stage script loads, before any of it
// runs, the flags of spots the connected seed has already checked (client-published, per
// chapter) are set to kHidden in the save, so their markers never spawn, first area of a new
// game included. Only for a save of that seed or a new Archipelago one (fingerprint 0 with
// the Archipelago save mark; never a normal MGS2 save). A Continue
// doesn't load the script again and restores the save data from before this ran, so those
// markers do spawn then; picking one up again gives nothing twice, and the client says so
// in the item feed.
//
// MGSHDFix has no patterns in this function (checked 2026-12-02).

#include "pickups.hpp"

#include <cstdint>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include <safetyhook.hpp>

#include "game.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"

namespace {

constexpr std::ptrdiff_t kItem = 0x5C;
constexpr std::ptrdiff_t kNameOverride = 0x258;
constexpr std::int32_t kRazor = 28;
constexpr std::size_t kCallbackScan = 24;  // the flag write is the callback's first statement
constexpr char kOfflineName[] = "AP ITEM (OFFLINE)";
constexpr char kVanillaName[] = "INVALID AP SAVE";
constexpr char kOtherSeedName[] = "INVALID AP SEED";

constexpr std::uintptr_t kVarbufPointerRva = 0x00949330;
constexpr std::uintptr_t kPlayerPointerRva = 0x00949340;
constexpr std::ptrdiff_t kFingerprint = 0x2FC;   // varbuf: u32 seed fingerprint (the client's)
constexpr std::ptrdiff_t kApSaveMark = 0x2F6;    // varbuf: 1 = started as an Archipelago new game
constexpr std::ptrdiff_t kLoadCounter = 0x4CA;   // player struct: area-load counter
// Value for a hidden (already-checked) spot. A marker spawns only while its flag is 0; a
// pickup writes the area-load counter | 0x80. 0x01 hides the marker without looking like a
// pickup in this save, so the client still gives the item if this save hasn't had it
// (2026-12-04: an older save had its later finds marked as picked up, and never got them).
// Same value as the client's HIDDEN.
constexpr std::uint8_t kHidden = 0x01;
constexpr std::size_t kVarbufSpan = 0x1000;

std::vector<SafetyHookMid> g_hooks;
int g_logged = 0;

// The location flag from a marker callback: the first varbuf byte variable in it,
// 22 00 hi lo C2 C1 (offset big-endian, then index 1, length 0). An inline spot (a vanilla
// actor turned into a marker, ap_patch.apply_inline) calls its flag proc instead: a call
// element 7N <proc id, 3 bytes little-endian>, with proc id = 0xA90000 | flag (MARKER_BASE).
// 2026-12-04: the Arsenal Stomach Cold Medicine (flag 0x988) said ARCHIPELAGO ITEM, the
// shared name, because only the first form was recognised.
std::uintptr_t deref(std::uintptr_t rva) {
    const auto at = game::module_base() + rva;
    if (!mem::readable(at, 8)) return 0;
    std::uintptr_t p = 0;
    std::memcpy(&p, reinterpret_cast<const void*>(at), 8);
    return p;
}

// The loaded save's seed fingerprint and Archipelago save mark. False if unreadable.
bool read_save(std::uint32_t& fingerprint, bool& ap_save) {
    const auto varbuf = deref(kVarbufPointerRva);
    if (!varbuf || !mem::readable(varbuf, kVarbufSpan)) return false;
    std::memcpy(&fingerprint, reinterpret_cast<const void*>(varbuf + kFingerprint), 4);
    ap_save = *reinterpret_cast<const std::uint8_t*>(varbuf + kApSaveMark) != 0;
    return true;
}

// kVanillaName / kOtherSeedName when the client won't track the loaded save, else nullptr.
const char* save_problem_name() {
    std::uint32_t fingerprint = 0;
    bool ap_save = false;
    if (!read_save(fingerprint, ap_save)) return nullptr;
    if (!fingerprint) return ap_save ? nullptr : kVanillaName;
    const auto seed = link::seed_fingerprint();  // 0 when not connected: can't tell, so offline
    return seed && fingerprint != seed ? kOtherSeedName : nullptr;
}

int marker_flag(std::uintptr_t callback) {
    if (!mem::readable(callback, kCallbackScan)) return -1;
    std::uint8_t bytes[kCallbackScan];
    std::memcpy(bytes, reinterpret_cast<const void*>(callback), sizeof(bytes));
    for (std::size_t i = 0; i + 6 <= sizeof(bytes); ++i)
        if (bytes[i] == 0x22 && bytes[i + 1] == 0x00 && bytes[i + 4] == 0xC2 && bytes[i + 5] == 0xC1)
            return (bytes[i + 2] << 8) | bytes[i + 3];
    for (std::size_t i = 0; i + 4 <= sizeof(bytes); ++i)
        if ((bytes[i] & 0xF0) == 0x70 && bytes[i + 3] == 0xA9 && bytes[i + 2] < 0x10)
            return (bytes[i + 2] << 8) | bytes[i + 1];
    return -1;
}

void on_pickup_setup(SafetyHookContext& ctx) {
    const auto actor = ctx.rbx;
    const auto callback = ctx.rax;
    if (!callback || !mem::readable(actor + kNameOverride, 8)) return;
    std::int32_t item = 0;
    std::memcpy(&item, reinterpret_cast<const void*>(actor + kItem), sizeof(item));
    if (item != kRazor) return;  // a vanilla pickup, not one of ours

    const int flag = marker_flag(callback);
    if (flag < 0) {
        if (g_logged++ < 5) LOG("pickups: Razor pickup with no flag in its callback");
        return;
    }
    const char* name = save_problem_name();
    if (!name) name = link::pickup_name(static_cast<std::uint16_t>(flag));
    if (!name) name = kOfflineName;  // not connected
    std::memcpy(reinterpret_cast<void*>(actor + kNameOverride), &name, sizeof(name));
    if (g_logged++ < 20) LOG("pickups: flag 0x%03X -> %s", flag, name);
}

// 1 Tanker (w0Xy), 2 Plant (w1X..w9X), 0 otherwise -- the client's CHAPTER_STAGE.
std::uint8_t chapter_of(const std::string& stage) {
    if (stage.size() != 4 || stage[0] != 'w' || stage[1] < '0' || stage[1] > '9' || stage[2] < '0' ||
        stage[2] > '9' || stage[3] < 'a' || stage[3] > 'z')
        return 0;
    return stage[1] == '0' ? 1 : 2;
}

}  // namespace

namespace pickups {

void before_stage(const std::string& stage) {
    const auto chapter = chapter_of(stage);
    if (!chapter) return;
    std::uint32_t seed = 0;
    std::vector<std::pair<std::uint16_t, std::uint8_t>> spots;
    if (!link::checked_spots(seed, spots) || spots.empty()) return;
    const auto varbuf = deref(kVarbufPointerRva);
    const auto player = deref(kPlayerPointerRva);
    if (!varbuf || !player || !mem::readable(varbuf, kVarbufSpan) || !mem::readable(player + kLoadCounter, 1)) return;
    std::uint32_t save_seed = 0;
    bool ap_save = false;
    if (!read_save(save_seed, ap_save)) return;
    if (save_seed != 0 && save_seed != seed) return;  // another seed's save: leave it alone
    if (save_seed == 0 && !ap_save) return;           // a normal MGS2 save: leave it alone
    int marked = 0;
    for (const auto& [flag, spot_chapter] : spots) {
        if (spot_chapter != chapter || flag >= kVarbufSpan) continue;
        auto* byte = reinterpret_cast<std::uint8_t*>(varbuf + flag);
        if (*byte == 0) { *byte = kHidden; ++marked; }
    }
    if (marked) LOG("pickups: %s: %d already-checked spot(s) hidden before it loaded", stage.c_str(), marked);
}

void install() {
    // call <read block param> / mov [rbx+0A8h],rax / jmp / mov cl,'e'  -- hooked at the mov.
    const auto at = mem::scan("E8 ?? ?? ?? ?? 48 89 83 A8 00 00 00 EB ?? B1 65", "pickup actor setup (callback)");
    if (!at) return;
    auto result = safetyhook::MidHook::create(reinterpret_cast<void*>(at + 5), on_pickup_setup);
    if (!result) {
        LOG("hook FAILED: pickup names (safetyhook error %d)", static_cast<int>(result.error().type));
        return;
    }
    g_hooks.push_back(std::move(*result));
    LOG("hooked: pickup names at exe+0x%llX", static_cast<unsigned long long>(at + 5 - game::module_base()));
}

}  // namespace pickups
