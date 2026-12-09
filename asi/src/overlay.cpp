// Text overlay: draws over the game's frame right before IDXGISwapChain::Present.
//
// MGSHDFix draws its own overlay from a mid-hook on the game's call to Present (in the
// exe), so we hook Present itself in dxgi instead: no shared hook site, and ours runs
// after MGSHDFix's drawing. The Present address comes from the game's own swap chain,
// read by a mid-hook a few instructions before that call (0.5.0 made a throwaway device
// and swap chain instead; MGSHDFix's CreateSwapChain hook adopted it as the game's, and
// the game crashed in d3d11 once we released it. Never create D3D objects of our own
// through DXGI factories: MGSHDFix watches them).
//
// Text uses stb_easy_font (public domain), a small vector font made of quads, drawn as
// coloured triangles with a drop shadow. The game's D3D11 state is saved and restored
// around our draw.

#include "overlay.hpp"

#include <windows.h>

#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi.h>

#include <atomic>
#include <cstdint>
#include <cstring>
#include <string>
#include <deque>
#include <vector>

#include <safetyhook.hpp>

#define STB_EASY_FONT_IMPLEMENTATION
#pragma warning(disable : 4505)  // stb helpers we don't use (reported at end of file)
#pragma warning(push)
#pragma warning(disable : 4244 4245 4267 4456 4457 4701)
#include <stb_easy_font.h>
#pragma warning(pop)

#include "game.hpp"
#include "grants.hpp"
#include "sound.hpp"
#include "link.hpp"
#include "log.hpp"
#include "memory.hpp"

namespace {

std::atomic<bool> g_status_enabled = false;  // bottom-left status label
std::atomic<bool> g_feed_enabled = false;    // top-left item messages
// Vanilla mode: the game isn't patched for Archipelago (no patched scripts). Only a
// startup notice (fades) and, while the client runs, a warning line are drawn.
std::atomic<bool> g_vanilla = false;
ULONGLONG g_notice_start = 0;                // first vanilla frame (render thread)
constexpr ULONGLONG kNoticeDelayMs = 1000;
constexpr ULONGLONG kNoticeShowMs = 8000;
constexpr ULONGLONG kNoticeFadeMs = 1000;
std::string g_plugin_version;  // set once in install(), before the hook is enabled
SafetyHookInline g_present_hook;

// ------------------------------------------------------------------------ resources

const char kShader[] = R"(
cbuffer CB : register(b0) { float2 screen; float2 pad; };
struct VSIn  { float3 pos : POSITION; float4 col : COLOR; };
struct PSIn  { float4 pos : SV_Position; float4 col : COLOR; };
PSIn VS(VSIn i) {
    PSIn o;
    o.pos = float4(i.pos.x / screen.x * 2.0 - 1.0, 1.0 - i.pos.y / screen.y * 2.0, 0.0, 1.0);
    o.col = i.col;
    return o;
}
float4 PS(PSIn i) : SV_Target { return i.col; }
)";

struct Vertex {  // same layout as stb_easy_font's output
    float x, y, z;
    std::uint8_t rgba[4];
};
constexpr UINT kMaxVertices = 6 * 4096;

struct Resources {
    ID3D11Device* device = nullptr;  // not owned; identifies which device these belong to
    ID3D11VertexShader* vs = nullptr;
    ID3D11PixelShader* ps = nullptr;
    ID3D11InputLayout* layout = nullptr;
    ID3D11Buffer* vb = nullptr;
    ID3D11Buffer* cb = nullptr;
    ID3D11BlendState* blend = nullptr;
    ID3D11RasterizerState* raster = nullptr;
    ID3D11DepthStencilState* depth = nullptr;
    bool failed = false;  // don't retry every frame after a failure

    template <typename T>
    static void release(T*& p) { if (p) { p->Release(); p = nullptr; } }

    void reset() {
        release(vs); release(ps); release(layout); release(vb); release(cb);
        release(blend); release(raster); release(depth);
        device = nullptr;
        failed = false;
    }

    bool create(ID3D11Device* dev) {
        reset();
        device = dev;
        failed = true;

        HMODULE compiler = LoadLibraryW(L"d3dcompiler_47.dll");
        auto compile = compiler ? reinterpret_cast<pD3DCompile>(GetProcAddress(compiler, "D3DCompile")) : nullptr;
        if (!compile) { LOG("overlay: d3dcompiler_47.dll / D3DCompile not available"); return false; }

        ID3DBlob* vs_blob = nullptr;
        ID3DBlob* ps_blob = nullptr;
        ID3DBlob* errors = nullptr;
        auto ok = [&](HRESULT hr, const char* what) {
            if (SUCCEEDED(hr)) return true;
            LOG("overlay: %s failed (0x%08lX)%s%s", what, static_cast<unsigned long>(hr), errors ? ": " : "",
                errors ? static_cast<const char*>(errors->GetBufferPointer()) : "");
            return false;
        };
        bool good = ok(compile(kShader, sizeof(kShader) - 1, "overlay", nullptr, nullptr, "VS", "vs_4_0", 0, 0,
                               &vs_blob, &errors), "compile VS") &&
                    ok(compile(kShader, sizeof(kShader) - 1, "overlay", nullptr, nullptr, "PS", "ps_4_0", 0, 0,
                               &ps_blob, &errors), "compile PS") &&
                    ok(dev->CreateVertexShader(vs_blob->GetBufferPointer(), vs_blob->GetBufferSize(), nullptr, &vs),
                       "CreateVertexShader") &&
                    ok(dev->CreatePixelShader(ps_blob->GetBufferPointer(), ps_blob->GetBufferSize(), nullptr, &ps),
                       "CreatePixelShader");
        if (good) {
            const D3D11_INPUT_ELEMENT_DESC elements[] = {
                {"POSITION", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 0, D3D11_INPUT_PER_VERTEX_DATA, 0},
                {"COLOR", 0, DXGI_FORMAT_R8G8B8A8_UNORM, 0, 12, D3D11_INPUT_PER_VERTEX_DATA, 0},
            };
            good = ok(dev->CreateInputLayout(elements, 2, vs_blob->GetBufferPointer(), vs_blob->GetBufferSize(), &layout),
                      "CreateInputLayout");
        }
        release(vs_blob); release(ps_blob); release(errors);
        if (!good) return false;

        D3D11_BUFFER_DESC vbd{kMaxVertices * sizeof(Vertex), D3D11_USAGE_DYNAMIC, D3D11_BIND_VERTEX_BUFFER,
                              D3D11_CPU_ACCESS_WRITE, 0, 0};
        D3D11_BUFFER_DESC cbd{16, D3D11_USAGE_DYNAMIC, D3D11_BIND_CONSTANT_BUFFER, D3D11_CPU_ACCESS_WRITE, 0, 0};
        D3D11_BLEND_DESC bd{};
        bd.RenderTarget[0] = {TRUE, D3D11_BLEND_SRC_ALPHA, D3D11_BLEND_INV_SRC_ALPHA, D3D11_BLEND_OP_ADD,
                              D3D11_BLEND_ONE, D3D11_BLEND_INV_SRC_ALPHA, D3D11_BLEND_OP_ADD,
                              D3D11_COLOR_WRITE_ENABLE_ALL};
        D3D11_RASTERIZER_DESC rd{};
        rd.FillMode = D3D11_FILL_SOLID;
        rd.CullMode = D3D11_CULL_NONE;
        rd.DepthClipEnable = TRUE;
        D3D11_DEPTH_STENCIL_DESC dd{};
        dd.DepthEnable = FALSE;
        dd.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ZERO;
        dd.DepthFunc = D3D11_COMPARISON_ALWAYS;

        if (!ok(dev->CreateBuffer(&vbd, nullptr, &vb), "CreateBuffer (vertices)") ||
            !ok(dev->CreateBuffer(&cbd, nullptr, &cb), "CreateBuffer (constants)") ||
            !ok(dev->CreateBlendState(&bd, &blend), "CreateBlendState") ||
            !ok(dev->CreateRasterizerState(&rd, &raster), "CreateRasterizerState") ||
            !ok(dev->CreateDepthStencilState(&dd, &depth), "CreateDepthStencilState"))
            return false;

        failed = false;
        LOG("overlay: D3D11 resources ready");
        return true;
    }
};
Resources g_res;

// ----------------------------------------------------------------- saved D3D11 state

struct SavedState {
    ID3D11RenderTargetView* rtvs[D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT] = {};
    ID3D11DepthStencilView* dsv = nullptr;
    ID3D11BlendState* blend = nullptr;
    float blend_factor[4] = {};
    UINT sample_mask = 0;
    ID3D11DepthStencilState* depth = nullptr;
    UINT stencil_ref = 0;
    ID3D11RasterizerState* raster = nullptr;
    D3D11_VIEWPORT viewports[D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE] = {};
    UINT viewport_count = D3D11_VIEWPORT_AND_SCISSORRECT_OBJECT_COUNT_PER_PIPELINE;
    ID3D11InputLayout* layout = nullptr;
    D3D11_PRIMITIVE_TOPOLOGY topology = D3D11_PRIMITIVE_TOPOLOGY_UNDEFINED;
    ID3D11Buffer* vb = nullptr;
    UINT vb_stride = 0, vb_offset = 0;
    ID3D11VertexShader* vs = nullptr;
    ID3D11PixelShader* ps = nullptr;
    ID3D11GeometryShader* gs = nullptr;
    ID3D11HullShader* hs = nullptr;
    ID3D11DomainShader* ds = nullptr;
    ID3D11Buffer* vs_cb = nullptr;

    void save(ID3D11DeviceContext* ctx) {
        ctx->OMGetRenderTargets(D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT, rtvs, &dsv);
        ctx->OMGetBlendState(&blend, blend_factor, &sample_mask);
        ctx->OMGetDepthStencilState(&depth, &stencil_ref);
        ctx->RSGetState(&raster);
        ctx->RSGetViewports(&viewport_count, viewports);
        ctx->IAGetInputLayout(&layout);
        ctx->IAGetPrimitiveTopology(&topology);
        ctx->IAGetVertexBuffers(0, 1, &vb, &vb_stride, &vb_offset);
        ctx->VSGetShader(&vs, nullptr, nullptr);
        ctx->PSGetShader(&ps, nullptr, nullptr);
        ctx->GSGetShader(&gs, nullptr, nullptr);
        ctx->HSGetShader(&hs, nullptr, nullptr);
        ctx->DSGetShader(&ds, nullptr, nullptr);
        ctx->VSGetConstantBuffers(0, 1, &vs_cb);
    }

    void restore(ID3D11DeviceContext* ctx) {
        ctx->OMSetRenderTargets(D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT, rtvs, dsv);
        ctx->OMSetBlendState(blend, blend_factor, sample_mask);
        ctx->OMSetDepthStencilState(depth, stencil_ref);
        ctx->RSSetState(raster);
        ctx->RSSetViewports(viewport_count, viewports);
        ctx->IASetInputLayout(layout);
        ctx->IASetPrimitiveTopology(topology);
        ctx->IASetVertexBuffers(0, 1, &vb, &vb_stride, &vb_offset);
        ctx->VSSetShader(vs, nullptr, 0);
        ctx->PSSetShader(ps, nullptr, 0);
        ctx->GSSetShader(gs, nullptr, 0);
        ctx->HSSetShader(hs, nullptr, 0);
        ctx->DSSetShader(ds, nullptr, 0);
        ctx->VSSetConstantBuffers(0, 1, &vs_cb);

        for (auto*& rtv : rtvs) Resources::release(rtv);
        Resources::release(dsv); Resources::release(blend); Resources::release(depth);
        Resources::release(raster); Resources::release(layout); Resources::release(vb);
        Resources::release(vs); Resources::release(ps); Resources::release(gs);
        Resources::release(hs); Resources::release(ds); Resources::release(vs_cb);
    }
};

// ---------------------------------------------------------------------------- text

// Appends `text` as triangles: top-left at (x, y) in pixels, glyphs `scale` pixels per
// font unit (a capital is 7 units tall).
void add_text(std::vector<Vertex>& out, const char* text, float x, float y, float scale,
              std::uint8_t r, std::uint8_t g, std::uint8_t b, std::uint8_t a) {
    static char quads[64 * 1024];
    unsigned char colour[4] = {r, g, b, a};
    const int count = stb_easy_font_print(0, 0, const_cast<char*>(text), colour, quads, sizeof(quads));
    const auto* v = reinterpret_cast<const Vertex*>(quads);
    for (int q = 0; q < count; ++q, v += 4) {
        static constexpr int kOrder[6] = {0, 1, 2, 0, 2, 3};
        for (const int k : kOrder) {
            if (out.size() >= kMaxVertices) return;
            Vertex vertex = v[k];
            vertex.x = x + vertex.x * scale;
            vertex.y = y + vertex.y * scale;
            vertex.z = 0.0f;
            out.push_back(vertex);
        }
    }
}

// stb_easy_font only has printable ASCII (it reads past its table otherwise).
std::string printable(const std::string& text) {
    std::string out;
    for (const unsigned char c : text) out.push_back(c >= 32 && c < 127 ? static_cast<char>(c) : '?');
    return out;
}

// The status label's two lines and the second line's colour.
struct Label {
    std::string versions, status;
    std::uint8_t r, g, b;
};

Label make_label() {
    const auto s = link::poll();
    Label label;
    label.versions = "Archipelago " + (s.client_version.empty() ? std::string() : printable(s.client_version) + " ") +
                     "| plugin " + g_plugin_version;
    if (s.connected && (s.other_seed_save || s.vanilla_save)) {
        // The client leaves this save alone (it says so in the item feed too).
        label.status = "Connected as " + printable(s.slot) +
                       (s.other_seed_save ? " - this save is from another seed (not tracked)"
                                          : " - not an Archipelago save (not tracked)");
        label.r = 245, label.g = 225, label.b = 80;  // yellow
    } else if (s.connected) {
        label.status = "Connected as " + printable(s.slot);
        label.r = 120, label.g = 220, label.b = 120;
    } else if (s.seed_mismatch) {
        label.status = "Connected as " + printable(s.slot) + " - seed version mismatch (seed " +
                       printable(s.seed_version) + ", client " + printable(s.client_version) + ")";
        label.r = 245, label.g = 225, label.b = 80;  // yellow
    } else if (s.client_running) {
        label.status = "Client running, not connected";
        label.r = 240, label.g = 190, label.b = 90;
    } else {
        label.status = "Client not running";
        label.r = 240, label.g = 110, label.b = 110;
    }
    return label;
}

// ---------------------------------------------------------------- item message feed
//
// Top-left, oldest line at the top. Each line shows for 5 s, then fades out over 1 s; at
// most 10 lines, so a burst pushes the oldest out early.

constexpr std::size_t kFeedMaxLines = 10;
constexpr ULONGLONG kFeedShowMs = 5000;
constexpr ULONGLONG kFeedFadeMs = 1000;

struct FeedLine {
    std::string text;  // with \x01 colour markers
    ULONGLONG at;      // GetTickCount64 when it arrived
};
std::deque<FeedLine> g_feed;  // render thread

// Archipelago's usual colours, by the client's codes '0'..'7' (plugin_link.COLOURS).
constexpr std::uint8_t kPalette[8][3] = {
    {230, 230, 230},  // 0 text
    {238, 0, 238},    // 1 this player
    {255, 200, 0},    // 2 another player (gold: AP's pale yellow was hard to tell from the white text)
    {175, 153, 239},  // 3 progression item
    {109, 139, 232},  // 4 useful item
    {0, 238, 238},    // 5 filler item
    {250, 128, 114},  // 6 trap
    {0, 255, 127},    // 7 location
};

// Same as printable(), but keeps the colour markers.
std::string printable_markup(const std::string& text) {
    std::string out;
    for (std::size_t i = 0; i < text.size(); ++i) {
        const unsigned char c = static_cast<unsigned char>(text[i]);
        if (c == 0x01 && i + 1 < text.size()) {
            out.push_back('\x01');
            out.push_back(text[++i]);
        } else if (c >= 0x80) {
            // One '?' per UTF-8 character, not per byte.
            while (i + 1 < text.size() && (static_cast<unsigned char>(text[i + 1]) & 0xC0) == 0x80) ++i;
            out.push_back('?');
        } else {
            out.push_back(c >= 32 && c < 127 ? static_cast<char>(c) : '?');
        }
    }
    return out;
}

// Draws one line of markup, segment by segment, at alpha `a` (shadow included).
void add_markup(std::vector<Vertex>& out, const std::string& text, float x, float y, float scale, float shadow,
                std::uint8_t a) {
    // Two passes, shadow first, so no segment's shadow covers an earlier segment's text.
    for (int pass = 0; pass < 2; ++pass) {
        float pen = x;
        int colour = 0;
        std::string segment;
        auto flush = [&] {
            if (segment.empty()) return;
            const auto* rgb = kPalette[colour];
            if (pass == 0)
                add_text(out, segment.c_str(), pen + shadow, y + shadow, scale, 0, 0, 0,
                         static_cast<std::uint8_t>(a * 180 / 255));
            else
                add_text(out, segment.c_str(), pen, y, scale, rgb[0], rgb[1], rgb[2], a);
            pen += static_cast<float>(stb_easy_font_width(segment.data())) * scale;
            segment.clear();
        };
        for (std::size_t i = 0; i < text.size(); ++i) {
            if (text[i] == '\x01' && i + 1 < text.size()) {
                flush();
                const int code = text[++i] - '0';
                colour = code >= 0 && code < 8 ? code : 0;
            } else {
                segment.push_back(text[i]);
            }
        }
        flush();
    }
}

void update_feed(ULONGLONG now) {
    for (auto& message : link::new_messages()) {
        g_feed.push_back({printable_markup(message), now});
        if (g_feed.size() > kFeedMaxLines) g_feed.pop_front();
    }
    while (!g_feed.empty() && now - g_feed.front().at >= kFeedShowMs + kFeedFadeMs) g_feed.pop_front();
}

void draw(IDXGISwapChain* swap) {
    const bool vanilla = g_vanilla.load(std::memory_order_relaxed);
    const bool status = !vanilla && g_status_enabled.load(std::memory_order_relaxed);
    const bool feed = !vanilla && g_feed_enabled.load(std::memory_order_relaxed);
    if (feed) update_feed(GetTickCount64());

    // Startup notice, either mode, only while the client is NOT running: it tells a
    // player who may want the other mode how to switch (0.8.3 / 0.8.6 tests). With the
    // client running they want Archipelago: no notice, and in vanilla mode a warning
    // line instead (it can't do anything without the patched scripts). The notice waits
    // kNoticeDelayMs before showing, long enough for an already-running client's
    // heartbeat to be seen, so it doesn't flash up first.
    float notice_fade = 0.0f;
    const ULONGLONG now = GetTickCount64();
    const auto client = link::poll();
    const bool client_warning = vanilla && client.client_running;
    if (!g_notice_start) g_notice_start = now + kNoticeDelayMs;
    if (vanilla) {
        // Normal MGS2: a timed hint, only without the client.
        if (!client.client_running && now >= g_notice_start) {
            const ULONGLONG age = now - g_notice_start;
            notice_fade = age <= kNoticeShowMs                  ? 1.0f
                          : age >= kNoticeShowMs + kNoticeFadeMs ? 0.0f
                          : 1.0f - static_cast<float>(age - kNoticeShowMs) / static_cast<float>(kNoticeFadeMs);
        }
    } else {
        // Patched: stays up whenever the client isn't connected, since the game can't really
        // be played then (0.13.0 test, user). Fades in and out over kNoticeFadeMs.
        static float shown = 0.0f;
        static ULONGLONG last = now;
        const float step = static_cast<float>(now - last) / static_cast<float>(kNoticeFadeMs);
        last = now;
        const bool want = now >= g_notice_start && !client.connected;
        shown = want ? (shown + step > 1.0f ? 1.0f : shown + step) : (shown - step < 0.0f ? 0.0f : shown - step);
        notice_fade = shown;
    }
    if (!status && !(feed && !g_feed.empty()) && notice_fade <= 0.0f && !client_warning) return;

    ID3D11Device* device = nullptr;
    if (FAILED(swap->GetDevice(__uuidof(ID3D11Device), reinterpret_cast<void**>(&device))) || !device) return;
    if (device != g_res.device) g_res.create(device);
    if (g_res.failed) { device->Release(); return; }

    ID3D11DeviceContext* ctx = nullptr;
    device->GetImmediateContext(&ctx);
    ID3D11Texture2D* backbuffer = nullptr;
    ID3D11RenderTargetView* rtv = nullptr;
    if (SUCCEEDED(swap->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&backbuffer))) &&
        SUCCEEDED(device->CreateRenderTargetView(backbuffer, nullptr, &rtv))) {
        D3D11_TEXTURE2D_DESC desc{};
        backbuffer->GetDesc(&desc);
        const float width = static_cast<float>(desc.Width);
        const float height = static_cast<float>(desc.Height);

        // Bottom-left status label and top-left item feed, with drop shadows, sized to
        // the output height (a capital is about 12 px tall at 1080p).
        static std::vector<Vertex> vertices;
        vertices.clear();
        const float scale = height / 1080.0f * 1.75f;
        const float margin = height * 0.02f;
        const float line = 11.0f * scale;
        const float shadow = scale * 0.6f;
        if (status) {
            const auto label = make_label();
            const float x = margin;
            const float y2 = height - margin - 7.0f * scale;  // status line (bottom)
            const float y1 = y2 - line;                         // versions line
            add_text(vertices, label.versions.c_str(), x + shadow, y1 + shadow, scale, 0, 0, 0, 180);
            add_text(vertices, label.status.c_str(), x + shadow, y2 + shadow, scale, 0, 0, 0, 180);
            add_text(vertices, label.versions.c_str(), x, y1, scale, 225, 225, 225, 210);
            add_text(vertices, label.status.c_str(), x, y2, scale, label.r, label.g, label.b, 210);
        }
        if (notice_fade > 0.0f) {
            const float notice_scale = height / 1080.0f * 2.0f;
            const auto alpha = static_cast<std::uint8_t>(230.0f * notice_fade);
            // Vanilla: neutral (0.8.1 test), the player may just want normal MGS2. Patched and
            // not connected: what to do, since the game can't really be played like this.
            const std::string first =
                vanilla ? "\x01" "0Archipelago plugin " + g_plugin_version + " installed - playing normal MGS2"
                : client.client_running
                    ? std::string("\x01" "6This game is patched for Archipelago" "\x01"
                                  "0 - connect the client to your Archipelago server to play")
                    : std::string("\x01" "6This game is patched for Archipelago" "\x01"
                                  "0 - connect the MGS2 Archipelago Client to play");
            const std::string second =
                vanilla ? "\x01" "0To play Archipelago, close the game and open the MGS2 Archipelago Client"
                        : "\x01" "0To play normal MGS2 instead, close the game and type /unpatch in the "
                                  "MGS2 Archipelago Client";
            add_markup(vertices, first, margin, margin, notice_scale, notice_scale * 0.6f, alpha);
            add_markup(vertices, second, margin, margin + 11.0f * notice_scale, notice_scale, notice_scale * 0.6f,
                       alpha);
        }
        if (client_warning) {
            const char* warning = "Archipelago client running, but the game isn't patched - close it and type /patch";
            const float y = height - margin - 7.0f * scale;
            add_text(vertices, warning, margin + shadow, y + shadow, scale, 0, 0, 0, 180);
            add_text(vertices, warning, margin, y, scale, 245, 225, 80, 220);
        }
        if (feed) {
            // A bit larger than the status label (0.7.0 test: "slightly bigger"; 2.25 in
            // 0.7.1 was too big).
            const float feed_scale = height / 1080.0f * 2.0f;
            const float feed_line = 11.0f * feed_scale;
            const float feed_shadow = feed_scale * 0.6f;
            float y = margin + (notice_fade > 0.0f ? 2.0f * 11.0f * height / 1080.0f * 2.0f + feed_line * 0.5f : 0.0f);
            for (const auto& entry : g_feed) {
                const ULONGLONG age = now - entry.at;
                const float fade = age <= kFeedShowMs ? 1.0f
                                   : 1.0f - static_cast<float>(age - kFeedShowMs) / static_cast<float>(kFeedFadeMs);
                const auto alpha = static_cast<std::uint8_t>(230.0f * (fade < 0.0f ? 0.0f : fade));
                if (alpha) add_markup(vertices, entry.text, margin, y, feed_scale, feed_shadow, alpha);
                y += feed_line;
            }
        }

        SavedState saved;
        saved.save(ctx);

        D3D11_MAPPED_SUBRESOURCE mapped{};
        if (SUCCEEDED(ctx->Map(g_res.vb, 0, D3D11_MAP_WRITE_DISCARD, 0, &mapped))) {
            std::memcpy(mapped.pData, vertices.data(), vertices.size() * sizeof(Vertex));
            ctx->Unmap(g_res.vb, 0);
        }
        if (SUCCEEDED(ctx->Map(g_res.cb, 0, D3D11_MAP_WRITE_DISCARD, 0, &mapped))) {
            const float constants[4] = {width, height, 0.0f, 0.0f};
            std::memcpy(mapped.pData, constants, sizeof(constants));
            ctx->Unmap(g_res.cb, 0);
        }

        const D3D11_VIEWPORT viewport{0.0f, 0.0f, width, height, 0.0f, 1.0f};
        const UINT stride = sizeof(Vertex), offset = 0;
        const float blend_factor[4] = {};
        ctx->OMSetRenderTargets(1, &rtv, nullptr);
        ctx->OMSetBlendState(g_res.blend, blend_factor, 0xFFFFFFFF);
        ctx->OMSetDepthStencilState(g_res.depth, 0);
        ctx->RSSetState(g_res.raster);
        ctx->RSSetViewports(1, &viewport);
        ctx->IASetInputLayout(g_res.layout);
        ctx->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ctx->IASetVertexBuffers(0, 1, &g_res.vb, &stride, &offset);
        ctx->VSSetShader(g_res.vs, nullptr, 0);
        ctx->VSSetConstantBuffers(0, 1, &g_res.cb);
        ctx->PSSetShader(g_res.ps, nullptr, 0);
        ctx->GSSetShader(nullptr, nullptr, 0);
        ctx->HSSetShader(nullptr, nullptr, 0);
        ctx->DSSetShader(nullptr, nullptr, 0);
        ctx->Draw(static_cast<UINT>(vertices.size()), 0);

        saved.restore(ctx);
    }
    Resources::release(rtv);
    Resources::release(backbuffer);
    ctx->Release();
    device->Release();
}

HRESULT STDMETHODCALLTYPE on_present(IDXGISwapChain* swap, UINT sync_interval, UINT flags) {
    if (!(flags & DXGI_PRESENT_TEST)) draw(swap);
    return g_present_hook.call<HRESULT>(swap, sync_interval, flags);
}

// The game's present function (RVA 0x42A40, rdi = renderer) loads its swap chain with
// mov rcx,[rdi+2B0h] just before MGSHDFix's hooked `call [rax+40h]` (Present). We hook
// that load (not MGSHDFix's bytes) and note the swap chain; the worker then hooks Present.
std::vector<SafetyHookMid> g_mid_hooks;
std::atomic<IDXGISwapChain*> g_game_swap = nullptr;

void on_game_present(SafetyHookContext& ctx) {
    grants::on_frame();  // every frame, game thread, between frames
    sound::on_frame();
    if (g_game_swap.load(std::memory_order_relaxed)) return;
    IDXGISwapChain* swap = nullptr;
    std::memcpy(&swap, reinterpret_cast<const void*>(ctx.rdi + 0x2B0), sizeof(swap));
    if (swap) g_game_swap.store(swap);
}

}  // namespace

namespace overlay {

void install(const char* plugin_version) {
    g_plugin_version = printable(plugin_version);
    // mov rcx,[rdi+2B0h] / test rcx,rcx / je / mov rax,[rcx] / lea edx,[rbp+1] / xor r8d,r8d
    const auto site = mem::scan("48 8B 8F B0 02 00 00 48 85 C9 74 ?? 48 8B 01 8D 55 01 45 33 C0",
                                "game present (swap chain load)");
    if (!site) return;
    auto result = safetyhook::MidHook::create(reinterpret_cast<void*>(site), on_game_present);
    if (!result) {
        LOG("hook FAILED: game present (safetyhook error %d)", static_cast<int>(result.error().type));
        return;
    }
    g_mid_hooks.push_back(std::move(*result));
    LOG("hooked: game present at exe+0x%llX (waiting for the swap chain)",
        static_cast<unsigned long long>(site - game::module_base()));
}

void tick() {
    if (g_present_hook) return;
    IDXGISwapChain* swap = g_game_swap.load();
    if (!swap) return;
    void* present = nullptr;
    if (!mem::readable(reinterpret_cast<std::uintptr_t>(swap), sizeof(void*))) return;
    void** vtable = *reinterpret_cast<void***>(swap);
    if (!mem::readable(reinterpret_cast<std::uintptr_t>(vtable) + 8 * sizeof(void*), sizeof(void*))) return;
    present = vtable[8];  // IDXGISwapChain::Present

    // The game presents from another thread, so create the hook disabled and only enable
    // it once g_present_hook holds it (on_present calls through it).
    auto result = safetyhook::InlineHook::create(present, reinterpret_cast<void*>(&on_present),
                                                 safetyhook::InlineHook::StartDisabled);
    if (!result) {
        LOG("hook FAILED: IDXGISwapChain::Present (safetyhook error %d)", static_cast<int>(result.error().type));
        g_game_swap.store(nullptr);  // don't retry; leaves the label off
        g_mid_hooks.clear();
        return;
    }
    g_present_hook = std::move(*result);
    if (!g_present_hook.enable()) { LOG("hook FAILED: IDXGISwapChain::Present (enable)"); return; }
    LOG("hooked: IDXGISwapChain::Present at %p (swap chain %p)", present, static_cast<void*>(swap));
}

void set_vanilla(bool vanilla) { g_vanilla.store(vanilla, std::memory_order_relaxed); }

void set_enabled(bool status_label, bool item_feed) {
    g_status_enabled.store(status_label, std::memory_order_relaxed);
    g_feed_enabled.store(item_feed, std::memory_order_relaxed);
}

}  // namespace overlay
