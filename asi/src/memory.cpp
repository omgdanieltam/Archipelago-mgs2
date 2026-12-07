#include "memory.hpp"

#include <windows.h>

#include <cstdio>
#include <cstring>
#include <optional>
#include <vector>

#include "game.hpp"
#include "log.hpp"

namespace {

// Pattern token: a byte, or nullopt for a "??" wildcard.
std::vector<std::optional<std::uint8_t>> parse(std::string_view pattern) {
    std::vector<std::optional<std::uint8_t>> out;
    std::size_t i = 0;
    while (i < pattern.size()) {
        if (pattern[i] == ' ') { ++i; continue; }
        if (pattern[i] == '?') {
            out.emplace_back(std::nullopt);
            while (i < pattern.size() && pattern[i] == '?') ++i;
            continue;
        }
        out.emplace_back(static_cast<std::uint8_t>(std::strtoul(std::string(pattern.substr(i, 2)).c_str(), nullptr, 16)));
        i += 2;
    }
    return out;
}

}  // namespace

namespace mem {

std::span<const std::uint8_t> text_section() {
    static std::span<const std::uint8_t> text = [] {
        const auto base = game::module_base();
        const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS*>(base + dos->e_lfanew);
        const auto* section = IMAGE_FIRST_SECTION(nt);
        for (WORD i = 0; i < nt->FileHeader.NumberOfSections; ++i, ++section) {
            if (std::memcmp(section->Name, ".text", 5) == 0)
                return std::span<const std::uint8_t>(
                    reinterpret_cast<const std::uint8_t*>(base + section->VirtualAddress),
                    section->Misc.VirtualSize);
        }
        return std::span<const std::uint8_t>();
    }();
    return text;
}

namespace {

std::vector<std::uintptr_t> find_all(std::string_view pattern) {
    const auto tokens = parse(pattern);
    const auto text = text_section();
    std::vector<std::uintptr_t> found;
    if (tokens.empty() || text.size() < tokens.size()) return found;
    for (std::size_t at = 0; at + tokens.size() <= text.size(); ++at) {
        bool ok = true;
        for (std::size_t k = 0; k < tokens.size(); ++k) {
            if (tokens[k] && text[at + k] != *tokens[k]) { ok = false; break; }
        }
        if (ok) found.push_back(reinterpret_cast<std::uintptr_t>(text.data() + at));
    }
    return found;
}

unsigned long long rva(std::uintptr_t address) {
    return static_cast<unsigned long long>(address - game::module_base());
}

}  // namespace

std::uintptr_t scan(std::string_view pattern, const char* name) {
    const auto found = find_all(pattern);
    if (found.empty()) {
        LOG("scan FAILED: %s (%.*s)", name, static_cast<int>(pattern.size()), pattern.data());
        return 0;
    }
    LOG("scan ok: %s at exe+0x%llX%s", name, rva(found.front()),
        found.size() > 1 ? " (WARNING: pattern not unique, using the first)" : "");
    return found.front();
}

std::vector<std::uintptr_t> scan_all(std::string_view pattern, const char* name) {
    const auto found = find_all(pattern);
    if (found.empty())
        LOG("scan FAILED: %s (%.*s)", name, static_cast<int>(pattern.size()), pattern.data());
    for (const auto address : found) LOG("scan ok: %s at exe+0x%llX", name, rva(address));
    return found;
}

std::vector<std::uintptr_t> find_calls(std::uintptr_t function) {
    std::vector<std::uintptr_t> calls;
    const auto text = text_section();
    if (!function || text.size() < 5) return calls;
    const auto base = reinterpret_cast<std::uintptr_t>(text.data());
    for (std::size_t at = 0; at + 5 <= text.size(); ++at) {
        if (text[at] != 0xE8) continue;
        std::int32_t rel;
        std::memcpy(&rel, text.data() + at + 1, sizeof(rel));
        if (base + at + 5 + rel == function) calls.push_back(base + at);
    }
    return calls;
}

std::uintptr_t rip_target(std::uintptr_t insn, int disp_offset, int insn_length) {
    std::int32_t disp = 0;
    std::memcpy(&disp, reinterpret_cast<const void*>(insn + disp_offset), sizeof(disp));
    return insn + insn_length + disp;
}

bool readable(std::uintptr_t address, std::size_t size) {
    if (!address) return false;
    MEMORY_BASIC_INFORMATION info{};
    std::uintptr_t at = address;
    const std::uintptr_t end = address + size;
    while (at < end) {
        if (!VirtualQuery(reinterpret_cast<const void*>(at), &info, sizeof(info))) return false;
        if (info.State != MEM_COMMIT || (info.Protect & (PAGE_NOACCESS | PAGE_GUARD))) return false;
        at = reinterpret_cast<std::uintptr_t>(info.BaseAddress) + info.RegionSize;
    }
    return true;
}

bool dump_text(const wchar_t* path) {
    const auto text = text_section();
    if (text.empty()) return false;
    FILE* f = nullptr;
    if (_wfopen_s(&f, path, L"wb") || !f) return false;
    const bool ok = std::fwrite(text.data(), 1, text.size(), f) == text.size();
    std::fclose(f);
    return ok;
}

}  // namespace mem
