// Safe item grants (#5).
//
// The client used to write items straight into the game's memory from its own process,
// about 4 times a second, timing its writes with "stable for a few seconds" heuristics.
// Now it queues each logical step (one item plus its received-items counter, a stash
// flush, a new game's setup ...) as one batch of writes in the link, and the plugin
// applies the whole batch at a single point in the game's frame: the game's present
// function (RVA 0x42A40), between one frame's updates and the next.
//
// Batch (link offset 32768, written by worlds/mgs2/client/plugin_link.py):
//   +0  u32 id         +4  u32 status: 0 none, 1 submitted, 2 applied, 3 rejected
//   +8  u32 op count   +12 u32 reject info (op index + 1, or 0xFFFF = area changed)
//   +16 char[8] stage the client saw (first 4 chars compared)
//   +32 ops, 16 bytes each: u8 base (0 varbuf, 1 player struct, 2 inventory struct),
//       u8 size (1/2/4), u8 check, u8 pad, u32 offset, u32 value, u32 expected
//
// A write with check set only goes through if the memory still holds `expected` (what
// the client read before computing it): otherwise the whole batch is rejected and the
// client re-reads and redoes it, so nothing the game changed in between (ammo fired, an
// item used) is lost or overwritten. A batch also waits ~0.5 s after a stage script
// load, and is rejected if the area isn't the one the client saw.

#include "grants.hpp"

#include <windows.h>

#include <atomic>
#include <cstdint>
#include <cstring>

#include "game.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"

namespace {

constexpr std::size_t kBatch = 32768;
constexpr std::size_t kOps = kBatch + 32;
constexpr std::size_t kOpSize = 16;
constexpr std::uint32_t kMaxOps = 64;
constexpr std::uint32_t kSubmitted = 1, kApplied = 2, kRejected = 3;
constexpr std::uint32_t kAreaChanged = 0xFFFF;
constexpr std::uint64_t kSettleFrames = 30;  // after a script load (~0.5 s at 60 fps)

constexpr std::uintptr_t kVarbufPointerRva = 0x00949330;
constexpr std::uintptr_t kPlayerPointerRva = 0x00949340;
constexpr std::uintptr_t kInventoryPointerRva = 0x01540C20;

std::atomic<std::uint64_t> g_frame = 0;
std::atomic<std::uint64_t> g_last_load_frame = 0;
std::atomic<DWORD> g_frame_thread = 0;
int g_logged = 0;

std::uint32_t u32(std::size_t offset) {
    std::uint32_t v = 0;
    if (auto* p = link::at(offset)) std::memcpy(&v, const_cast<const std::uint8_t*>(p), 4);
    return v;
}

void set_u32(std::size_t offset, std::uint32_t v) {
    if (auto* p = link::at(offset)) std::memcpy(const_cast<std::uint8_t*>(p), &v, 4);
}

std::uintptr_t deref(std::uintptr_t rva) {
    const auto at = game::module_base() + rva;
    if (!mem::readable(at, 8)) return 0;
    std::uintptr_t p = 0;
    std::memcpy(&p, reinterpret_cast<const void*>(at), 8);
    return p;
}

void finish(std::uint32_t id, std::uint32_t status, std::uint32_t info, const char* why) {
    set_u32(kBatch + 12, info);
    set_u32(kBatch + 4, status);
    if (g_logged++ < 40) LOG("grants: batch %u %s", id, why);
}

}  // namespace

namespace grants {

void enable() {
    link::set_capability(link::kCapGrants);
    LOG("grants: applying the client's item writes in the game's frame");
}

void note_script_load() {
    g_last_load_frame = g_frame.load();
    static bool logged = false;
    if (!logged) {
        logged = true;
        const DWORD frame_thread = g_frame_thread.load();
        LOG("grants: script loads on thread %lu, frame hook on thread %lu%s", GetCurrentThreadId(), frame_thread,
            frame_thread && frame_thread != GetCurrentThreadId() ? " (DIFFERENT threads)" : "");
    }
}

void on_frame() {
    const auto frame = ++g_frame;
    if (frame == 1) g_frame_thread = GetCurrentThreadId();
    link::frame_heartbeat(static_cast<std::uint32_t>(frame));

    if (u32(kBatch + 4) != kSubmitted) return;
    if (frame - g_last_load_frame.load() < kSettleFrames) return;  // just loaded: wait

    const auto id = u32(kBatch);
    const auto count = u32(kBatch + 8);
    if (count > kMaxOps) { finish(id, kRejected, 0, "rejected (too many writes)"); return; }

    char stage[5] = {};
    if (auto* p = link::at(kBatch + 16)) std::memcpy(stage, const_cast<const std::uint8_t*>(p), 4);
    const auto current = game::current_stage();
    if (!current || current->compare(0, 4, stage) != 0) {
        finish(id, kRejected, kAreaChanged, "rejected (area changed)");
        return;
    }

    const std::uintptr_t bases[3] = {deref(kVarbufPointerRva), deref(kPlayerPointerRva),
                                     deref(kInventoryPointerRva)};
    struct Op {
        std::uintptr_t address;
        std::uint32_t size, value, expected;
        bool check;
    };
    Op ops[kMaxOps];
    for (std::uint32_t i = 0; i < count; ++i) {
        const auto at = kOps + i * kOpSize;
        auto* raw = link::at(at);
        if (!raw) return;
        std::uint8_t head[4];
        std::memcpy(head, const_cast<const std::uint8_t*>(raw), 4);
        const std::uint32_t base = head[0], size = head[1];
        if (base > 2 || !bases[base] || (size != 1 && size != 2 && size != 4)) {
            finish(id, kRejected, i + 1, "rejected (bad write)");
            return;
        }
        ops[i] = {bases[base] + u32(at + 4), size, u32(at + 8), u32(at + 12), head[2] != 0};
        if (!mem::readable(ops[i].address, size)) {
            finish(id, kRejected, i + 1, "rejected (address not readable)");
            return;
        }
        if (ops[i].check) {
            std::uint32_t now = 0;
            std::memcpy(&now, reinterpret_cast<const void*>(ops[i].address), size);
            if (now != ops[i].expected) {
                finish(id, kRejected, i + 1, "rejected (value changed since the client read it)");
                return;
            }
        }
    }
    for (std::uint32_t i = 0; i < count; ++i)
        std::memcpy(reinterpret_cast<void*>(ops[i].address), &ops[i].value, ops[i].size);
    finish(id, kApplied, 0, count == 1 ? "applied (1 write)" : "applied");
}

}  // namespace grants
