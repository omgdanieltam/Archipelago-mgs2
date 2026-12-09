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

// Item messages the client queued since the last call, oldest first, with the client's
// colour markup ( + '0'..'7'). Render thread.
std::vector<std::string> new_messages();

// The name a marker pickup should show, by its location flag (the varbuf byte it sets),
// or nullptr if the client hasn't given one (not linked). The pointer stays valid for the
// session. Game thread.
const char* pickup_name(std::uint16_t flag);

// Spots the connected seed has already checked: (location flag, chapter) pairs, and the
// seed's fingerprint. False if none could be read (no link, or torn by a client write).
bool checked_spots(std::uint32_t& fingerprint, std::vector<std::pair<std::uint16_t, std::uint8_t>>& out);

// The connected seed's fingerprint (what the client stamps into its saves at varbuf 0x2FC),
// or 0 when the client isn't connected. Game thread.
std::uint32_t seed_fingerprint();

// Raw access to the shared block (nullptr before open() or past its end), for grants.cpp.
volatile std::uint8_t* at(std::size_t offset);

// Plugin capabilities the client checks before using a feature.
constexpr std::uint32_t kCapGrants = 1;
constexpr std::uint32_t kCapSound = 2;
void set_capability(std::uint32_t bits);

// The plugin's mode, for the client: it only changes the game in kModeArchipelago.
constexpr std::uint32_t kModeVanilla = 1, kModeArchipelago = 2;
void set_mode(std::uint32_t mode);

// Bumped every game frame, so the client can tell the plugin is alive.
void frame_heartbeat(std::uint32_t frame);

}  // namespace link
