// Item-received sound.
//
// The game's sound-effect call (RVA 0x6FAF0, 344 callers; the New Game menus use it for
// cursor moves and confirms with ids 0xF7-0xF9): (channel, volume, id) with channel 0x20,
// volume 0..0x3F and id 0..0x7FF, packed and queued to the sound system (0x5D740). We call
// it from the game's present function, on the game thread, like the game's own callers.
//
// The client asks for a sound through the link (offset 192, bumped per request; 196 the
// sound id, 0 = the item sound from the INI). It decides when: items received from other
// players, of the classes in [sound] classes (published at link offset 208 as an item-flag
// mask: progression 1, useful 2, trap 4; 0 = all), with its own cooldown so a release
// doesn't play 80 sounds.
// The item sound is 0xF2 by default (chosen by ear, 2026-12-03; SOUND_IDS.md in mgs2-dev
// lists the others).


#include "sound.hpp"

#include <cstdint>
#include <cstring>

#include "game.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"

namespace {

using PlaySe = void (*)(int channel, int volume, int id);

constexpr std::size_t kRequest = 192, kRequestId = 196, kClassMask = 208;
constexpr int kChannel = 0x20;

PlaySe g_play = nullptr;
int g_item_id = 0;
int g_volume = 0x3F;
std::uint32_t g_last_request = 0;
bool g_have_last = false;
int g_logged = 0;

std::uint32_t u32(std::size_t offset) {
    std::uint32_t v = 0;
    if (auto* p = link::at(offset)) std::memcpy(&v, const_cast<const std::uint8_t*>(p), 4);
    return v;
}

}  // namespace

namespace sound {

void install(int item_id, int volume, unsigned class_mask) {
    g_item_id = item_id & 0x7FF;
    g_volume = volume < 0 ? 0 : volume > 0x3F ? 0x3F : volume;
    // cmp ecx,20h / je / int3 / and ecx,3Fh / movzx eax,dl / mov edx,3Fh / xorps xmm0,xmm0
    const auto at = mem::scan("83 F9 20 74 01 CC 83 E1 3F 0F B6 C2 BA 3F 00 00 00 0F 57 C0", "play sound effect");
    if (!at) return;
    g_play = reinterpret_cast<PlaySe>(at);
    if (auto* p = link::at(kClassMask)) {
        const std::uint32_t mask = class_mask;
        std::memcpy(const_cast<std::uint8_t*>(p), &mask, 4);
    }
    link::set_capability(link::kCapSound);
    LOG("sound: item sound 0x%X at volume %d, for item classes 0x%X", g_item_id, g_volume, class_mask);
}

void on_frame() {
    if (!g_play) return;
    const auto request = u32(kRequest);
    if (!g_have_last) {  // requests from before the game started aren't replayed
        g_have_last = true;
        g_last_request = request;
        return;
    }
    if (request == g_last_request) return;
    g_last_request = request;
    const auto asked = u32(kRequestId);
    const int id = asked ? static_cast<int>(asked & 0x7FF) : g_item_id;
    g_play(kChannel, g_volume, id);
    if (g_logged++ < 20) LOG("sound: played 0x%X", id);
}

}  // namespace sound
