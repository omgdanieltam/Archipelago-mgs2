#include "log.hpp"

#include <windows.h>

#include <share.h>

#include <cstdarg>
#include <cstdio>
#include <mutex>
#include <string>

namespace {
FILE* g_file = nullptr;
std::mutex g_mutex;
}  // namespace

namespace ap_log {

void open(const wchar_t* asi_path) {
    std::wstring path(asi_path);
    const auto dot = path.find_last_of(L'.');
    path = (dot == std::wstring::npos ? path : path.substr(0, dot)) + L".log";
    std::lock_guard lock(g_mutex);
    // Deny writers but allow readers, so the log can be read while the game runs.
    g_file = _wfsopen(path.c_str(), L"w", _SH_DENYWR);
}

void write(const char* fmt, ...) {
    std::lock_guard lock(g_mutex);
    if (!g_file) return;
    SYSTEMTIME t;
    GetLocalTime(&t);
    std::fprintf(g_file, "[%02d:%02d:%02d.%03d] ", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
    va_list args;
    va_start(args, fmt);
    std::vfprintf(g_file, fmt, args);
    va_end(args);
    std::fputc('\n', g_file);
    std::fflush(g_file);  // keep the log useful if the game crashes
}

void close() {
    std::lock_guard lock(g_mutex);
    if (g_file) std::fclose(g_file);
    g_file = nullptr;
}

}  // namespace ap_log
