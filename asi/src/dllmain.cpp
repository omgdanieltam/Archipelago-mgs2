// MGS2 Archipelago plugin.
//
// Loaded by Ultimate ASI Loader (installed by MGSHDFix, as winhttp.dll) from <MGS2>\plugins.
// Logs to MGS2Archipelago.log beside the .asi; optional settings in MGS2Archipelago.ini.
//
// Current features: stage scripts patched in memory as they load (scripts.cpp; [scripts]
// patch, default on; needs ap_patch.py --plugin), the New Game menu edits in menu.cpp ([menu] force_normal, hide_others,
// chapters_only, move_rows, skip_dogtags, shortcuts; all default on), a status label shown at all times
// (overlay.cpp: versions and client connection, fed by the client through link.cpp;
// [overlay] status_label, default on), the item feed in the top-left (overlay.cpp;
// [overlay] item_feed, default on; [feed] picks which server messages also show there), and a stage/difficulty log. With [debug] dump_text=1
// (off by default; development only) it also saves the decrypted .text to
// MGS2Archipelago_text.bin if that file is missing (for offline disassembly; the exe is
// SteamStub-encrypted on disk).

#include <windows.h>

#include <cstdint>
#include <cwchar>
#include <cwctype>
#include <filesystem>
#include <iterator>
#include <optional>
#include <string>

#include "filecache.hpp"
#include "game.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"
#include "menu.hpp"
#include "overlay.hpp"
#include "grants.hpp"
#include "pickups.hpp"
#include "scripts.hpp"
#include "sound.hpp"

#define AP_ASI_VERSION "0.15.1"

namespace {

HMODULE g_self = nullptr;

std::filesystem::path self_path() {
    wchar_t path[MAX_PATH] = {};
    GetModuleFileNameW(g_self, path, MAX_PATH);
    return path;
}

// e.g. [menu] force_normal=1 in MGS2Archipelago.ini (missing file or key = default).
bool setting(const wchar_t* section, const wchar_t* key, bool fallback) {
    auto ini = self_path().replace_extension(L".ini");
    return GetPrivateProfileIntW(section, key, fallback ? 1 : 0, ini.c_str()) != 0;
}

// A text setting, lower-cased (e.g. [sound] classes=useful).
std::wstring setting_text(const wchar_t* section, const wchar_t* key, const wchar_t* fallback) {
    auto ini = self_path().replace_extension(L".ini");
    wchar_t text[64] = {};
    GetPrivateProfileStringW(section, key, fallback, text, 64, ini.c_str());
    std::wstring out(text);
    if (const auto comment = out.find(L';'); comment != std::wstring::npos) out.erase(comment);  // "x ; note"
    while (!out.empty() && std::iswspace(out.back())) out.pop_back();
    for (auto& c : out) c = static_cast<wchar_t>(std::towlower(c));
    return out;
}

// A number setting; accepts decimal or 0x hex (e.g. [sound] item_id=0xF2).
int setting_int(const wchar_t* section, const wchar_t* key, int fallback) {
    auto ini = self_path().replace_extension(L".ini");
    wchar_t text[32] = {};
    GetPrivateProfileStringW(section, key, L"", text, 32, ini.c_str());
    if (!text[0]) return fallback;
    wchar_t* end = nullptr;
    const long value = std::wcstol(text, &end, 0);
    return end != text ? static_cast<int>(value) : fallback;
}

DWORD WINAPI worker(LPVOID) {
    const auto asi = self_path();
    ap_log::open(asi.c_str());

    wchar_t exe_path[MAX_PATH] = {};
    GetModuleFileNameW(nullptr, exe_path, MAX_PATH);
    LOG("MGS2 Archipelago plugin %s loaded", AP_ASI_VERSION);
    LOG("host: %ls", exe_path);
    LOG("module base: 0x%llX", static_cast<unsigned long long>(game::module_base()));
    link::open(AP_ASI_VERSION);

    bool ready = false;
    bool overlay_on = false;
    std::optional<std::string> last_stage;
    std::optional<std::uint8_t> last_difficulty;
    for (;;) {
        const auto stage = game::current_stage();
        const auto difficulty = game::current_difficulty();
        if (stage != last_stage) {
            LOG("stage: %s", stage ? stage->c_str() : "(not ready)");
            last_stage = stage;
        }
        if (difficulty != last_difficulty) {
            if (difficulty)
                LOG("difficulty: %u (%s)", *difficulty, game::difficulty_name(*difficulty));
            else
                LOG("difficulty: (not ready)");
            last_difficulty = difficulty;
        }

        // A non-empty stage means the game's own code is running, so SteamStub has long
        // since decrypted .text, and the title menu hasn't opened yet ("init" comes first).
        if (!ready && stage && !stage->empty()) {
            ready = true;
            // Whatever the settings below: MGSHDFix loads the models /patch lists either way.
            filecache::install();
            // First: the title script (n_title) loads about a second after "init".
            // Archipelago mode only when the game is patched (patched scripts present);
            // otherwise vanilla: no menu edits, no label or feed, just a startup notice.
            const bool patched =
                setting(L"scripts", L"patch", true) && scripts::install(asi.parent_path().c_str());
            LOG("mode: %s", patched ? "Archipelago" : "vanilla (not patched for Archipelago)");
            link::set_mode(patched ? link::kModeArchipelago : link::kModeVanilla);
            const auto dump = asi.parent_path() / L"MGS2Archipelago_text.bin";
            if (setting(L"debug", L"dump_text", false) && !std::filesystem::exists(dump))
                LOG("dumping .text to %ls: %s", dump.c_str(), mem::dump_text(dump.c_str()) ? "ok" : "FAILED");
            if (patched && setting(L"pickups", L"exact_names", true)) pickups::install();
            if (patched && setting(L"pickups", L"item_looks", true)) pickups::install_looks();
            if (patched && setting(L"grants", L"in_frame", true)) grants::enable();
            if (patched && setting(L"sound", L"enabled", true)) {
                // [sound] classes: progression | useful (progression + useful, default) | all
                const auto classes = setting_text(L"sound", L"classes", L"useful");
                const unsigned mask = classes == L"progression" ? 0x1u : classes == L"all" ? 0x0u : 0x3u;
                sound::install(setting_int(L"sound", L"item_id", 0xF2), setting_int(L"sound", L"volume", 0x3F), mask);
            }
            if (patched)
                menu::install(setting(L"menu", L"force_normal", true), setting(L"menu", L"hide_others", true),
                              setting(L"menu", L"chapters_only", true), setting(L"menu", L"move_rows", true),
                              setting(L"menu", L"skip_dogtags", true), setting(L"menu", L"shortcuts", true));
            const bool label = setting(L"overlay", L"status_label", true);
            const bool feed = setting(L"overlay", L"item_feed", true);
            if (patched) {
                // [feed]: which server messages the client also puts in the feed (bit order
                // in link.cpp, offset 236). Item lines are [overlay] item_feed's.
                struct Group { const wchar_t* key; bool on; };
                constexpr Group kGroups[] = {
                    {L"hints_for_you", true}, {L"hints_in_your_world", true}, {L"goals", true},
                    {L"release_collect", true}, {L"countdown", true}, {L"server", true},
                    {L"joins", false}, {L"chat", false}};
                std::uint32_t groups = 0;
                for (std::size_t i = 0; i < std::size(kGroups); ++i)
                    if (setting(L"feed", kGroups[i].key, kGroups[i].on)) groups |= 1u << i;
                link::set_feed_groups(groups);
                LOG("feed: message groups 0x%X", groups);
            }
            // The overlay's game-present hook also drives grants each frame, so it's always on
            // in Archipelago mode (label/feed only decide what's drawn).
            overlay_on = true;  // vanilla mode shows its notice; label/feed decide the rest
            if (overlay_on) {
                overlay::install(AP_ASI_VERSION);
                overlay::set_enabled(label, feed);
                overlay::set_vanilla(!patched);
            }
        }
        if (overlay_on) overlay::tick();
        Sleep(250);
    }
}

}  // namespace

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = module;
        DisableThreadLibraryCalls(module);
        // Don't do real work under the loader lock: hand off to a thread.
        if (HANDLE thread = CreateThread(nullptr, 0, worker, nullptr, 0, nullptr)) CloseHandle(thread);
    }
    return TRUE;
}
