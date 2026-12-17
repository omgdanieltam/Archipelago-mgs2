// In-memory stage script patching (replaces /patch rewriting the .gcx files on disk).
//
// GCL_LoadScript (RVA 0xA7B40, system\libgcl\command.c) takes one argument, the whole
// script file in memory, and keeps pointers into it in globals (proc table, strings,
// main) for as long as the stage runs. It has three callers:
//   0xA5BE2  the resource-loaded callback (rcx = file data, edx = name hash), which calls
//            it when the hash is the current stage's script: the normal stage load
//   0x1D6ABE, 0x1E140E  two other loaders (rcx = [rbx+50h] / [rbx+40h])
// MGSHDFix inline-hooks GCL_LoadScript itself, so we hook the three call instructions
// instead and swap rcx to our patched copy. MGSHDFix's hook then patches our copy, the
// same as it patched the files /patch wrote.
//
// Which copy: ap_patch.py --plugin writes plugins\MGS2Archipelago\gcx\<stage>.gcx and
// index.txt ("original-crc32 patched-crc32 stage"). The CRC covers the script up to the
// end of main, which the header gives (the file's full length isn't passed), so a game
// update that changes a script simply stops matching and that stage loads unpatched.
// A load whose CRC is a *patched* one means the files on disk are still patched (/patch):
// logged, and left alone (it still plays).
//
// Each load gets a fresh copy (vanilla reads the file anew each time, and the game or
// MGSHDFix may write into the script), from the patched file cached once per stage. The
// game keeps reading the copy it was given while the stage runs, and the two other
// loaders save and restore the current script around theirs (0xA7EC0 / 0xA7A80), so the
// last few copies per stage are kept and only older ones freed.

#include "scripts.hpp"

#include <windows.h>

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include <safetyhook.hpp>

#include "game.hpp"
#include "grants.hpp"
#include "pickups.hpp"
#include "shortcuts.hpp"
#include "log.hpp"
#include "memory.hpp"

namespace {

constexpr std::size_t kMaxScript = 16 * 1024 * 1024;  // sanity bound for the header walk

std::filesystem::path g_folder;
std::map<std::uint32_t, std::string> g_by_original;  // original CRC -> stage
std::map<std::uint32_t, std::string> g_by_patched;   // patched CRC -> stage
constexpr std::size_t kCopiesKept = 4;
std::map<std::uint32_t, std::vector<std::uint8_t>> g_files;                 // original CRC -> patched file
std::map<std::uint32_t, std::deque<std::vector<std::uint8_t>>> g_copies;    // handed to the game, newest last
std::set<std::uint32_t> g_reported;                  // CRCs already logged once
std::mutex g_mutex;
std::vector<SafetyHookMid> g_hooks;

std::uint32_t crc32(const std::uint8_t* data, std::size_t size) {
    static std::uint32_t table[256] = {};
    static bool ready = false;
    if (!ready) {
        for (std::uint32_t i = 0; i < 256; ++i) {
            std::uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
            table[i] = c;
        }
        ready = true;
    }
    std::uint32_t c = 0xFFFFFFFFu;
    for (std::size_t i = 0; i < size; ++i) c = table[(c ^ data[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

std::optional<std::uint32_t> read_u32(std::uintptr_t base, std::size_t offset) {
    if (offset > kMaxScript || !mem::readable(base + offset, 4)) return std::nullopt;
    std::uint32_t v;
    std::memcpy(&v, reinterpret_cast<const void*>(base + offset), 4);
    return v;
}

// Length up to the end of main, from the header (same walk as gcxpatch.script_end).
std::optional<std::size_t> script_end(std::uintptr_t base) {
    std::size_t p = 8;
    for (;;) {
        const auto a = read_u32(base, p), b = read_u32(base, p + 4);
        if (!a || !b) return std::nullopt;
        if (*a == 0 && *b == 0) break;
        p += 8;
    }
    const std::size_t strres = p + 8;
    const auto script_offset = read_u32(base, strres);
    if (!script_offset) return std::nullopt;
    const std::size_t size_at = strres + *script_offset;
    const auto proc_size = read_u32(base, size_at);
    if (!proc_size) return std::nullopt;
    const std::size_t main_size_at = size_at + 4 + *proc_size;
    const auto main_size = read_u32(base, main_size_at);
    if (!main_size) return std::nullopt;
    const std::size_t end = main_size_at + 4 + *main_size;
    if (end > kMaxScript || !mem::readable(base, end)) return std::nullopt;
    return end;
}

const std::vector<std::uint8_t>* patched_copy(std::uint32_t crc, const std::string& stage) {
    auto file_it = g_files.find(crc);
    if (file_it == g_files.end()) {
        std::ifstream file(g_folder / (stage + ".gcx"), std::ios::binary);
        if (!file) { LOG("scripts: %s: patched copy missing (%s.gcx)", stage.c_str(), stage.c_str()); return nullptr; }
        std::vector<std::uint8_t> data((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
        if (data.size() < 64) { LOG("scripts: %s: patched copy too small", stage.c_str()); return nullptr; }
        file_it = g_files.emplace(crc, std::move(data)).first;
    }
    auto& copies = g_copies[crc];
    copies.push_back(file_it->second);  // fresh copy for this load
    while (copies.size() > kCopiesKept) copies.pop_front();
    return &copies.back();
}

// Hook: at a call to GCL_LoadScript, rcx = the script about to load.
void on_load(SafetyHookContext& ctx) {
    grants::note_script_load();
    const auto script = ctx.rcx;
    const auto end = script_end(script);
    if (!end) return;
    const auto crc = crc32(reinterpret_cast<const std::uint8_t*>(script), *end);
    std::string stage;  // known for patched stages only (n_title among them)
    {
        std::lock_guard lock(g_mutex);
        if (const auto it = g_by_original.find(crc); it != g_by_original.end()) stage = it->second;
    }
    shortcuts::before_script(crc, stage);  // any stage, patched or not: a shortcut's cutscene stage

    std::lock_guard lock(g_mutex);
    if (const auto it = g_by_original.find(crc); it != g_by_original.end()) {
        pickups::before_stage(it->second);  // already-checked spots: not spawned
        if (const auto* copy = patched_copy(crc, it->second)) {
            ctx.rcx = reinterpret_cast<std::uintptr_t>(copy->data());
            if (g_reported.insert(crc).second)
                LOG("scripts: %s: patched in memory (%zu -> %zu bytes)", it->second.c_str(), *end, copy->size());
        }
    } else if (const auto pt = g_by_patched.find(crc); pt != g_by_patched.end()) {
        if (g_reported.insert(crc).second)
            LOG("scripts: %s: the game's file is already patched on disk (run /unpatch to test the plugin)",
                pt->second.c_str());
    } else if (g_reported.insert(crc).second) {
        LOG("scripts: script %08X (%zu bytes) not in the index: loaded as is", crc, *end);
    }
}

bool read_index() {
    std::ifstream file(g_folder / "index.txt");
    if (!file) return false;
    std::string line;
    while (std::getline(file, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream fields(line);
        std::string original, patched, stage;
        if (!(fields >> original >> patched >> stage)) continue;
        try {
            g_by_original[static_cast<std::uint32_t>(std::stoul(original, nullptr, 16))] = stage;
            g_by_patched[static_cast<std::uint32_t>(std::stoul(patched, nullptr, 16))] = stage;
        } catch (...) {
            LOG("scripts: bad index line: %s", line.c_str());
        }
    }
    return !g_by_original.empty();
}

}  // namespace

namespace scripts {

bool install(const wchar_t* plugin_folder) {
    g_folder = std::filesystem::path(plugin_folder) / L"MGS2Archipelago" / L"gcx";
    if (!read_index()) {
        LOG("scripts: no patched scripts at %ls: not patched for Archipelago (vanilla mode; "
            "type /patch in the MGS2 Archipelago Client to patch)", g_folder.c_str());
        return false;
    }
    LOG("scripts: %zu patched stage scripts in the index", g_by_original.size());

    // GCL_LoadScript: its 'LCGB' magic check (cmp edx,'LCGB' / jne / mov r9d,1 / add rcx,4)
    // sits 0x1E in; the first bytes may be MGSHDFix's hook jump.
    const auto magic = mem::scan("81 FA 4C 43 47 42 75 ?? 41 B9 01 00 00 00 48 83 C1 04",
                                 "GCL_LoadScript (+0x1E)");
    if (!magic) return false;
    const auto load_script = magic - 0x1E;
    const auto calls = mem::find_calls(load_script);
    LOG("scripts: GCL_LoadScript at exe+0x%llX, %zu call site(s)",
        static_cast<unsigned long long>(load_script - game::module_base()), calls.size());
    for (const auto call : calls) {
        auto result = safetyhook::MidHook::create(reinterpret_cast<void*>(call), on_load);
        if (!result) {
            LOG("hook FAILED: script load at exe+0x%llX (safetyhook error %d)",
                static_cast<unsigned long long>(call - game::module_base()), static_cast<int>(result.error().type));
            continue;
        }
        g_hooks.push_back(std::move(*result));
        LOG("hooked: script load at exe+0x%llX", static_cast<unsigned long long>(call - game::module_base()));
    }
    return !g_hooks.empty();
}

}  // namespace scripts
