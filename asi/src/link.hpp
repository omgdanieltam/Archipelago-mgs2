#pragma once

// Client -> plugin link: a small named shared-memory block the Python client writes its
// status into (worlds/mgs2/client/plugin_link.py has the other side). See link.cpp.

#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace link {

// Creates (or opens, if the client got there first) the shared block.
void open(const char* plugin_version);

struct Status {
    bool client_running = false;  // the client's heartbeat moved in the last few seconds
    bool connected = false;       // connected to the AP server and playing the seed
    bool seed_mismatch = false;   // connected, but the seed was made with another apworld version
    bool other_seed_save = false; // connected, but the loaded save is from another seed
    bool vanilla_save = false;    // connected, but the loaded save is a normal MGS2 one
    std::string client_version;   // the client's apworld version ("" until first seen)
    std::string slot;             // slot name while connected (or seed_mismatch)
    std::string seed_version;     // the seed's apworld version, when seed_mismatch
};

// Latest client status. Cheap; fine to call every frame (render thread).
Status poll();

// Whether the last poll() saw a live client heartbeat (any thread; false until polled).
bool client_live();

// Item messages the client queued since the last call, oldest first, with the client's
// colour markup ( + '0'..'7'). Render thread.
std::vector<std::string> new_messages();

// The name a marker pickup should show, by its location flag (the varbuf byte it sets),
// or nullptr if the client hasn't given one (not linked). The pointer stays valid for the
// session. Game thread.
const char* pickup_name(std::uint16_t flag);

// The look of the item a marker pickup holds, by its location flag: the hashes of its box,
// shadow and label models (worlds/mgs2/client/looks.py). False if the client hasn't given
// one. Game thread.
struct Look {
    std::uint32_t box = 0, shadow = 0, label = 0;
};
bool pickup_look(std::uint16_t flag, Look& out);

// Spots the connected seed has already checked: (location flag, chapter) pairs, and the
// seed's fingerprint. False if none could be read (no link, or torn by a client write).
bool checked_spots(std::uint32_t& fingerprint, std::vector<std::pair<std::uint16_t, std::uint8_t>>& out);

// The connected seed's fingerprint (what the client stamps into its saves at varbuf 0x2FC),
// or 0 when the client isn't connected. Game thread.
std::uint32_t seed_fingerprint();

// The chapters in the connected seed: 0x02 Tanker, 0x04 Plant, or 0 when the client isn't
// connected (or is older than this). Game thread.
std::uint32_t seed_chapters();

// Raw access to the shared block (nullptr before open() or past its end), for grants.cpp.
volatile std::uint8_t* at(std::size_t offset);

// Plugin capabilities the client checks before using a feature.
constexpr std::uint32_t kCapGrants = 1;
constexpr std::uint32_t kCapSound = 2;
constexpr std::uint32_t kCapFeed = 4;  // the feed groups at offset 236 are set
void set_capability(std::uint32_t bits);

// Feed message groups from the INI's [feed] section (bit order in link.cpp, offset 236);
// sets kCapFeed so the client tells them apart from an older plugin's 0.
void set_feed_groups(std::uint32_t groups);

// The plugin's mode, for the client: it only changes the game in kModeArchipelago.
constexpr std::uint32_t kModeVanilla = 1, kModeArchipelago = 2;
void set_mode(std::uint32_t mode);

// Bumped every game frame, so the client can tell the plugin is alive.
void frame_heartbeat(std::uint32_t frame);

// Chapter shortcuts (shortcuts.cpp, planning/FEATURE_IDEAS.md #7).
// Unlocked bits for the connected seed, and that seed's fingerprint (0 when none / torn).
std::uint32_t shortcuts_unlocked(std::uint32_t& fingerprint);
// The shortcut the menu row shows (the client prepares its snapshot), -1 for none.
void set_shortcut_selected(int bit);
// Armed at the New Game confirm; cleared once applied or when the title loads. -1 = none.
void set_shortcut_armed(int bit);
int shortcut_armed();

struct Snapshot {
    std::uint32_t fingerprint = 0;
    int bit = -1;
    std::uint32_t script_crc = 0;      // original CRC of the cutscene stage's script
    std::vector<std::uint8_t> image;   // varbuf image
    std::vector<std::uint8_t> mask;    // bit i of byte i / 8 = copy varbuf byte i
};
// The client's snapshot block; false when empty or torn by a client write.
bool shortcut_snapshot(Snapshot& out);

}  // namespace link
