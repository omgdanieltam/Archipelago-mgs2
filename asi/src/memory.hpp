#pragma once

#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

// Finding code in the running game. The exe's .text is encrypted on disk (SteamStub,
// the .bind section) and only decrypted in memory, so all scanning happens in-process.
namespace mem {

// The game's .text section as loaded (already decrypted by the time plugins run).
std::span<const std::uint8_t> text_section();

// First match of an IDA-style pattern ("48 8B ?? 05") in .text, or 0. Logs the result
// under `name`; also warns if the pattern matches more than once (it should be unique).
std::uintptr_t scan(std::string_view pattern, const char* name);

// Every match, for code the game has more than one copy of. Logs the count and addresses.
std::vector<std::uintptr_t> scan_all(std::string_view pattern, const char* name);

// Every direct `call rel32` (E8) in .text whose target is `function`.
std::vector<std::uintptr_t> find_calls(std::uintptr_t function);

// Target of a RIP-relative operand: `insn` is the instruction's address, `disp_offset`
// where its 32-bit displacement sits, `insn_length` its full length.
std::uintptr_t rip_target(std::uintptr_t insn, int disp_offset, int insn_length);

// Whether [address, address + size) is committed, readable memory.
bool readable(std::uintptr_t address, std::size_t size);

// Writes .text (decrypted) to `path` for offline disassembly. Debug aid.
bool dump_text(const wchar_t* path);

}  // namespace mem
