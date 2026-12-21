// Client -> plugin link: named shared memory "Local\MGS2Archipelago", 65536 bytes.
//
// Whichever side starts first creates it; the other opens the same block. Layout
// (little-endian; keep in sync with worlds/mgs2/client/plugin_link.py):
//
//   0   char[8]  magic "MGS2APL\0"
//   8   u32      layout version (6)
//   12  u32      client heartbeat, bumped on every client poll (~4 times a second)
//   16  u32      connection state: 0 not connected, 1 connected, 2 connected but the
//                seed's apworld version doesn't match (the client won't touch the game),
//                3 connected but the loaded save is from another seed, 4 connected but the
//                loaded save is a normal MGS2 one (no Archipelago save mark); the client
//                leaves those saves alone
//   20  u32      sequence: odd while the client is writing, even when done
//   24  char[32] client (apworld) version, NUL-terminated UTF-8
//   56  char[64] slot name, NUL-terminated UTF-8 (empty when not connected)
//   120 char[32] plugin version (written by the plugin)
//   152 char[32] the seed's apworld version, when state is 2
//   184 u32      plugin capabilities (written by the plugin): bit 0 = applies grant batches,
//                bit 1 = plays the item sound, bit 2 = feed groups at 236 are set
//   188 u32      plugin frame heartbeat (written by the plugin, every game frame)
//   192 u32      sound request counter (client bumps it per request; see sound.cpp)
//   196 u32      requested sound id (0 = the item sound from the plugin's INI)
//   216 u32      the connected seed's fingerprint (0 when not connected)
//   212 u32      plugin mode (written by the plugin): 0 starting up, 1 normal MGS2 (not
//                patched), 2 Archipelago. The client only changes the game in mode 2.
//   208 u32      item classes that play the item sound ([sound] classes): AP item-flag mask,
//                1 progression, 3 progression + useful (default), 0 = every item
//   220 u32      chapter shortcuts unlocked for the connected seed (bit n = shortcut n);
//                0 when not connected or the seed has them off (client)
//   224 u32      the seed fingerprint that mask belongs to (client)
//   228 u32      shortcut armed (plugin, at the New Game confirm): bit + 1, 0 none
//   232 u32      shortcut selected (plugin, while the menu row shows one): bit + 1, 0 none;
//                the client keeps the snapshot block on it
//   236 u32      feed message groups ([feed] in the INI; plugin, with capability bit 2):
//                bit 0 hints for you, 1 hints in your world, 2 goals, 3 release / collect,
//                4 countdown, 5 server messages, 6 join / part, 7 chat. The client filters
//                its feed lines on it (item lines are [overlay] item_feed's).
//   240 u32      chapters in the connected seed (client): 0x02 Tanker, 0x04 Plant (the New Game
//                story mask's bits); 0 when not connected
//   256 u32      messages written so far (message n is in slot n % 16)
//   512 16 x char[256]  message slots: NUL-terminated UTF-8; a  byte followed by a
//                colour code ('0'..'7') switches colour for the text after it
//   8192 u32     pickup names: generation (bumped on every change)
//   8196 u32     pickup names: count
//   8200 entries of 48 bytes: u16 location flag, then the name (NUL-terminated ASCII)
//   32768 grant batch (see grants.cpp)
//   40960 checked spots: u32 generation, u32 seed fingerprint, u32 count, then entries of
//         4 bytes: u16 location flag, u8 chapter (1 Tanker, 2 Plant), u8 pad. Written by
//         the client while connected; the plugin marks them collected as each area's
//         script loads (pickups.cpp), so their markers never spawn.
//   49152 shortcut snapshot (client): u32 generation, u32 seed fingerprint, u32 bit + 1
//         (0 empty), u32 original script CRC of the shortcut's cutscene stage, then the
//         varbuf image (0x1C00 bytes) and its mask (0x380: bit i of byte i / 8 = copy byte
//         i). The plugin copies it as that script loads (shortcuts.cpp).
//   57344 pickup looks (client): u32 generation, u32 count, then 16-byte entries: u32
//         location flag, u32 hashes of the box, shadow and label models (pickups.cpp).
//
// The plugin only reads the client fields; a read that straddles a client write (sequence
// odd, or changed during the copy) is dropped and the last good one kept.

#include "link.hpp"

#include <windows.h>

#include <atomic>
#include <cstdint>
#include <cstring>
#include <deque>
#include <map>
#include <mutex>

#include "log.hpp"

namespace {

constexpr wchar_t kName[] = L"Local\\MGS2Archipelago";
constexpr DWORD kSize = 65536;
constexpr char kMagic[8] = {'M', 'G', 'S', '2', 'A', 'P', 'L', '\0'};
constexpr std::uint32_t kLayout = 6;
constexpr ULONGLONG kClientTimeoutMs = 3000;

constexpr std::size_t kHeartbeat = 12, kConnected = 16, kSequence = 20, kClientVersion = 24, kSlot = 56,
                      kPluginVersion = 120, kSeedVersion = 152;
constexpr std::size_t kClientVersionSize = 32, kSlotSize = 64, kPluginVersionSize = 32, kSeedVersionSize = 32;
constexpr std::size_t kMessageCount = 256, kMessages = 512, kMessageSlots = 16, kMessageSize = 256;
constexpr std::size_t kCapabilities = 184, kFrameHeartbeat = 188, kMode = 212, kSeedFingerprint = 216,
                      kBatchStatus = 32768 + 4;
constexpr std::size_t kShortcuts = 220, kShortcutsSeed = 224, kShortcutArmed = 228, kShortcutSelected = 232;
constexpr std::size_t kFeedGroups = 236;
constexpr std::size_t kSeedChapters = 240;
constexpr std::size_t kSnapshot = 49152, kSnapshotImage = 0x1C00, kSnapshotMask = 0x380;
constexpr std::size_t kNamesGeneration = 8192, kNamesCount = 8196, kNames = 8200, kNameEntry = 48, kMaxNames = 500;
constexpr std::size_t kLooks = 57344, kLookEntry = 16, kMaxLooks = 500;

volatile std::uint8_t* g_block = nullptr;

std::uint32_t read_u32(std::size_t offset) {
    return *reinterpret_cast<volatile std::uint32_t*>(g_block + offset);
}

std::string read_string(std::size_t offset, std::size_t size) {
    std::string out;
    for (std::size_t i = 0; i < size; ++i) {
        const char c = static_cast<char>(g_block[offset + i]);
        if (!c) break;
        out.push_back(c);
    }
    return out;
}

// Last good snapshot and heartbeat tracking (render thread only).
std::uint32_t g_last_heartbeat = 0;
ULONGLONG g_heartbeat_seen_at = 0;
bool g_heartbeat_known = false;
link::Status g_last;
std::uint32_t g_messages_seen = 0;  // render thread, after open()
std::atomic<bool> g_client_live = false;  // poll()'s last answer, for other threads

}  // namespace

namespace link {

void open(const char* plugin_version) {
    HANDLE mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, kSize, kName);
    if (!mapping) { LOG("link: CreateFileMapping failed (%lu)", GetLastError()); return; }
    const bool existed = GetLastError() == ERROR_ALREADY_EXISTS;
    void* view = MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, kSize);
    if (!view) { LOG("link: MapViewOfFile failed (%lu)", GetLastError()); CloseHandle(mapping); return; }
    // The mapping handle stays open for the life of the game (the view keeps it alive too).

    auto* block = static_cast<std::uint8_t*>(view);
    std::memcpy(block, kMagic, sizeof(kMagic));
    std::memcpy(block + 8, &kLayout, sizeof(kLayout));
    char version[kPluginVersionSize] = {};
    strncpy_s(version, plugin_version, _TRUNCATE);
    std::memcpy(block + kPluginVersion, version, sizeof(version));
    // A grant batch left submitted by a previous game session will never be applied by
    // that game: drop it (the client then sees it as not applied and redoes it).
    std::uint32_t status = 0;
    std::memcpy(&status, block + kBatchStatus, 4);
    if (status == 1) { status = 0; std::memcpy(block + kBatchStatus, &status, 4); }
    const std::uint32_t no_capabilities = 0;
    std::memcpy(block + kCapabilities, &no_capabilities, 4);
    std::memcpy(block + kMode, &no_capabilities, 4);  // starting up until set_mode()
    std::memcpy(block + kShortcutArmed, &no_capabilities, 4);     // nothing armed or selected
    std::memcpy(block + kShortcutSelected, &no_capabilities, 4);  // from an earlier session
    // Messages already there are from before the game started: don't replay them.
    std::memcpy(&g_messages_seen, block + kMessageCount, sizeof(g_messages_seen));
    std::atomic_thread_fence(std::memory_order_release);
    g_block = block;
    LOG("link: shared memory %ls ready (%s)", kName, existed ? "client already running" : "created");
}

Status poll() {
    if (!g_block) return g_last;

    const auto seq_before = read_u32(kSequence);
    if (!(seq_before & 1)) {
        Status s;
        const auto heartbeat = read_u32(kHeartbeat);
        const auto state = read_u32(kConnected);
        s.connected = state == 1 || state == 3 || state == 4;
        s.seed_mismatch = state == 2;
        s.other_seed_save = state == 3;
        s.vanilla_save = state == 4;
        s.client_version = read_string(kClientVersion, kClientVersionSize);
        s.slot = read_string(kSlot, kSlotSize);
        if (s.seed_mismatch) s.seed_version = read_string(kSeedVersion, kSeedVersionSize);
        if (read_u32(kSequence) == seq_before) {
            const ULONGLONG now = GetTickCount64();
            if (!g_heartbeat_known || heartbeat != g_last_heartbeat) {
                // The first value seen may be stale (a client that has since closed),
                // so only a change counts as a live client.
                if (g_heartbeat_known) g_heartbeat_seen_at = now;
                g_last_heartbeat = heartbeat;
                g_heartbeat_known = true;
            }
            s.client_running = g_heartbeat_seen_at && now - g_heartbeat_seen_at < kClientTimeoutMs;
            if (!s.client_running) s.connected = s.seed_mismatch = s.other_seed_save = s.vanilla_save = false;
            g_client_live.store(s.client_running, std::memory_order_relaxed);
            g_last = std::move(s);
        }
    }
    return g_last;
}

bool client_live() { return g_client_live.load(std::memory_order_relaxed); }

std::vector<std::string> new_messages() {
    std::vector<std::string> out;
    if (!g_block) return out;
    const auto seq_before = read_u32(kSequence);
    if (seq_before & 1) return out;  // client mid-write: try next frame
    const auto count = read_u32(kMessageCount);
    std::uint32_t first = g_messages_seen;
    if (count - first > kMessageSlots) first = count - static_cast<std::uint32_t>(kMessageSlots);  // missed some
    for (std::uint32_t n = first; n != count; ++n)
        out.push_back(read_string(kMessages + (n % kMessageSlots) * kMessageSize, kMessageSize));
    if (read_u32(kSequence) != seq_before) return {};  // changed while copying: retry next frame
    g_messages_seen = count;
    return out;
}

namespace {

// Pickup names (game thread). Strings handed to the game stay alive for the session: a
// pickup keeps the pointer until it's collected or the area unloads.
std::mutex g_names_mutex;
std::uint32_t g_names_generation = 0xFFFFFFFF;
std::map<std::uint16_t, const char*> g_names;
std::map<std::string, const char*> g_name_pool_index;
std::deque<std::string> g_name_pool;

const char* pooled(const std::string& name) {
    if (const auto it = g_name_pool_index.find(name); it != g_name_pool_index.end()) return it->second;
    const char* text = g_name_pool.emplace_back(name).c_str();
    g_name_pool_index.emplace(name, text);
    return text;
}

}  // namespace

const char* pickup_name(std::uint16_t flag) {
    if (!g_block) return nullptr;
    std::lock_guard lock(g_names_mutex);
    const auto seq_before = read_u32(kSequence);
    const auto generation = read_u32(kNamesGeneration);
    if (generation != g_names_generation && !(seq_before & 1)) {
        std::map<std::uint16_t, const char*> names;
        const auto count = read_u32(kNamesCount);
        for (std::uint32_t i = 0; i < count && i < kMaxNames; ++i) {
            const std::size_t at = kNames + i * kNameEntry;
            const auto entry_flag = static_cast<std::uint16_t>(g_block[at] | (g_block[at + 1] << 8));
            const auto name = read_string(at + 2, kNameEntry - 2);
            if (!name.empty()) names[entry_flag] = pooled(name);
        }
        if (read_u32(kSequence) == seq_before) {  // not torn by a client write
            g_names = std::move(names);
            g_names_generation = generation;
            LOG("link: %zu pickup names from the client", g_names.size());
        }
    }
    const auto it = g_names.find(flag);
    return it == g_names.end() ? nullptr : it->second;
}

bool pickup_look(std::uint16_t flag, Look& out) {
    static std::uint32_t known = 0xFFFFFFFF;
    static std::map<std::uint16_t, Look> looks;
    if (!g_block) return false;
    std::lock_guard lock(g_names_mutex);
    const auto seq_before = read_u32(kSequence);
    const auto generation = read_u32(kLooks);
    if (generation != known && !(seq_before & 1)) {
        std::map<std::uint16_t, Look> fresh;
        const auto count = read_u32(kLooks + 4);
        for (std::uint32_t i = 0; i < count && i < kMaxLooks; ++i) {
            const std::size_t at = kLooks + 8 + i * kLookEntry;
            fresh[static_cast<std::uint16_t>(read_u32(at))] = {read_u32(at + 4), read_u32(at + 8), read_u32(at + 12)};
        }
        if (read_u32(kSequence) == seq_before) {  // not torn by a client write
            looks = std::move(fresh);
            known = generation;
            LOG("link: %zu pickup looks from the client", looks.size());
        }
    }
    const auto it = looks.find(flag);
    if (it == looks.end()) return false;
    out = it->second;
    return true;
}

std::uint32_t seed_fingerprint() {
    return g_block ? read_u32(kSeedFingerprint) : 0;
}

std::uint32_t seed_chapters() {
    return g_block ? read_u32(kSeedChapters) : 0;
}

volatile std::uint8_t* at(std::size_t offset) {
    return g_block && offset < kSize ? g_block + offset : nullptr;
}

void set_capability(std::uint32_t bits) {
    if (!g_block) return;
    auto* p = reinterpret_cast<volatile std::uint32_t*>(g_block + kCapabilities);
    *p = *p | bits;
}

void set_feed_groups(std::uint32_t groups) {
    if (!g_block) return;
    *reinterpret_cast<volatile std::uint32_t*>(g_block + kFeedGroups) = groups;
    set_capability(kCapFeed);
}

void frame_heartbeat(std::uint32_t frame) {
    if (g_block) *reinterpret_cast<volatile std::uint32_t*>(g_block + kFrameHeartbeat) = frame;
}

bool checked_spots(std::uint32_t& fingerprint, std::vector<std::pair<std::uint16_t, std::uint8_t>>& out) {
    constexpr std::size_t kChecked = 40960, kEntries = kChecked + 12, kMaxEntries = 1024;
    out.clear();
    if (!g_block) return false;
    const auto seq_before = read_u32(kSequence);
    if (seq_before & 1) return false;
    fingerprint = read_u32(kChecked + 4);
    const auto count = read_u32(kChecked + 8);
    for (std::uint32_t i = 0; i < count && i < kMaxEntries; ++i) {
        const std::size_t at = kEntries + i * 4;
        out.emplace_back(static_cast<std::uint16_t>(g_block[at] | (g_block[at + 1] << 8)), g_block[at + 2]);
    }
    return read_u32(kSequence) == seq_before;
}

void set_mode(std::uint32_t mode) {
    if (g_block) *reinterpret_cast<volatile std::uint32_t*>(g_block + kMode) = mode;
}

std::uint32_t shortcuts_unlocked(std::uint32_t& fingerprint) {
    fingerprint = 0;
    if (!g_block) return 0;
    const auto seq_before = read_u32(kSequence);
    if (seq_before & 1) return 0;
    const auto mask = read_u32(kShortcuts);
    fingerprint = read_u32(kShortcutsSeed);
    if (read_u32(kSequence) != seq_before) { fingerprint = 0; return 0; }
    return mask;
}

void set_shortcut_selected(int bit) {
    if (g_block) *reinterpret_cast<volatile std::uint32_t*>(g_block + kShortcutSelected) = bit < 0 ? 0u : bit + 1u;
}

void set_shortcut_armed(int bit) {
    if (g_block) *reinterpret_cast<volatile std::uint32_t*>(g_block + kShortcutArmed) = bit < 0 ? 0u : bit + 1u;
}

int shortcut_armed() {
    if (!g_block) return -1;
    const auto v = read_u32(kShortcutArmed);
    return v ? static_cast<int>(v) - 1 : -1;
}

bool shortcut_snapshot(Snapshot& out) {
    if (!g_block) return false;
    const auto seq_before = read_u32(kSequence);
    if (seq_before & 1) return false;
    const auto bit_plus_one = read_u32(kSnapshot + 8);
    if (!bit_plus_one) return false;
    out.fingerprint = read_u32(kSnapshot + 4);
    out.bit = static_cast<int>(bit_plus_one) - 1;
    out.script_crc = read_u32(kSnapshot + 12);
    out.image.resize(kSnapshotImage);
    out.mask.resize(kSnapshotMask);
    for (std::size_t i = 0; i < kSnapshotImage; ++i) out.image[i] = g_block[kSnapshot + 16 + i];
    for (std::size_t i = 0; i < kSnapshotMask; ++i) out.mask[i] = g_block[kSnapshot + 16 + kSnapshotImage + i];
    return read_u32(kSequence) == seq_before;
}

}  // namespace link
