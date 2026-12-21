cmake_minimum_required(VERSION 3.20)
project(MGS2Archipelago LANGUAGES C CXX)

# MGS2 Master Collection is 64-bit; the plugin must be too.
if(NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "Build for x64 (e.g. cmake -A x64).")
endif()

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# Static CRT so players don't need the VC++ redistributable (applies to deps too).
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

# --- dependencies (downloaded at configure time, pinned) ---------------------
include(FetchContent)
# safetyhook: inline and mid-function hooks, the same library MGSHDFix uses.
# SAFETYHOOK_FETCH_ZYDIS pulls its disassembler dependency (Zydis) the same way.
set(SAFETYHOOK_FETCH_ZYDIS ON CACHE BOOL "" FORCE)
FetchContent_Declare(safetyhook
    GIT_REPOSITORY https://github.com/cursey/safetyhook.git
    GIT_TAG v0.6.9
    GIT_SHALLOW TRUE)
FetchContent_MakeAvailable(safetyhook)

# stb (public domain): stb_easy_font.h, a tiny vector font for the text overlay (MGSHDFix's
# overlay uses the same one), and stb_truetype.h for the menu label's font (asi/fonts/).
# Header-only, so just populate it.
FetchContent_Declare(stb
    GIT_REPOSITORY https://github.com/nothings/stb.git
    GIT_TAG 6b5799bae8a1fe3792691ef4b72ae26434c3e799)
FetchContent_MakeAvailable(stb)

# --- plugin -------------------------------------------------------------------
add_library(MGS2Archipelago SHARED
    src/dllmain.cpp
    src/log.cpp
    src/game.cpp
    src/memory.cpp
    src/menu.cpp
    src/overlay.cpp
    src/link.cpp
    src/scripts.cpp
    src/pickups.cpp
    src/grants.cpp
    src/sound.cpp
    src/shortcuts.cpp
    src/filecache.cpp
    src/resources.rc
)
target_compile_definitions(MGS2Archipelago PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX UNICODE _UNICODE)
target_compile_options(MGS2Archipelago PRIVATE /W4 /utf-8)
target_include_directories(MGS2Archipelago PRIVATE ${stb_SOURCE_DIR})
target_link_libraries(MGS2Archipelago PRIVATE safetyhook::safetyhook)

# Ultimate ASI Loader loads *.asi files: same DLL, different extension.
set_target_properties(MGS2Archipelago PROPERTIES SUFFIX ".asi")
