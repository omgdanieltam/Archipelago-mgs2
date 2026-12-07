#pragma once

// Plain-text log next to the .asi (MGS2Archipelago.log), overwritten on each launch.
namespace ap_log {

void open(const wchar_t* asi_path);
void write(const char* fmt, ...);
void close();

}  // namespace ap_log

#define LOG(...) ap_log::write(__VA_ARGS__)
