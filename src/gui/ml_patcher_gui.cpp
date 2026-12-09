#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif

#include <windows.h>
#include <windowsx.h>
#include <commdlg.h>
#include <dwmapi.h>
#include <gdiplus.h>
#include <shlobj.h>
#include <shlwapi.h>

#include <algorithm>
#include <array>
#include <cstdio>
#include <cwctype>
#include <deque>
#include <fstream>
#include <iomanip>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#pragma comment(lib, "gdiplus.lib")
#pragma comment(lib, "dwmapi.lib")
#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "comdlg32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "ole32.lib")

namespace Theme {
    static const Gdiplus::Color BgCanvas(0xFF, 0x09, 0x09, 0x09);
    static const Gdiplus::Color CardSurface(0xFF, 0x0E, 0x0E, 0x0F);
    static const Gdiplus::Color CardSelected(0xFF, 0x1A, 0x1B, 0x1E);
    static const Gdiplus::Color InputSurface(0xFF, 0x05, 0x05, 0x06);
    static const Gdiplus::Color PreviewBg(0xFF, 0x07, 0x07, 0x09);
    static const Gdiplus::Color BorderDark(0xFF, 0x2E, 0x2E, 0x32);
    static const Gdiplus::Color BorderHover(0xFF, 0x58, 0x58, 0x60);
    static const Gdiplus::Color PrimaryWhite(0xFF, 0xFF, 0xFF, 0xFF);
    static const Gdiplus::Color PrimaryBlack(0xFF, 0x00, 0x00, 0x00);
    static const Gdiplus::Color TextLight(0xFF, 0xE5, 0xE5, 0xE5);
    static const Gdiplus::Color TextMuted(0xFF, 0x8A, 0x8A, 0x92);
    static const Gdiplus::Color AccentGreen(0xFF, 0x22, 0xC5, 0x5E);
    static const Gdiplus::Color AccentGreenBg(0xFF, 0x0B, 0x26, 0x16);
    static const Gdiplus::Color AccentRed(0xFF, 0xEF, 0x44, 0x44);
    static const Gdiplus::Color AccentRedBg(0xFF, 0x2B, 0x0E, 0x0E);
    static const Gdiplus::Color AccentYellow(0xFF, 0xEA, 0xB3, 0x08);
    static const Gdiplus::Color AccentBlue(0xFF, 0x38, 0xBD, 0xF8);
    static const Gdiplus::Color AccentBlueBg(0xFF, 0x0A, 0x22, 0x30);
    static const Gdiplus::Color AccentPurple(0xFF, 0xC0, 0x84, 0xFC);
    static const Gdiplus::Color AccentPurpleBg(0xFF, 0x23, 0x11, 0x33);
    static const Gdiplus::Color SecondaryHoverBg(0xFF, 0x1A, 0x1A, 0x1D);
    static const Gdiplus::Color ScrollTrack(0xFF, 0x14, 0x14, 0x16);
    static const Gdiplus::Color ScrollThumb(0xFF, 0x4A, 0x4A, 0x54);
}

enum RoleGroupIdx {
    ROLE_JUNGLE = 0,
    ROLE_MID_LANER = 1,
    ROLE_GOLD_LANER = 2,
    ROLE_EXP_LANER = 3,
    ROLE_ROAMER = 4,
    ROLE_COUNT = 5
};

struct RoleGroupDef {
    const char* id;
    const wchar_t* label;
    const wchar_t* short_label;
    Gdiplus::Color accent;
    Gdiplus::Color bg;
};

static const RoleGroupDef kRoleGroups[ROLE_COUNT] = {
    { "jungle",     L"Jungle",     L"JGL",  Gdiplus::Color(0xFF, 0x10, 0xB9, 0x81), Gdiplus::Color(0xFF, 0x0A, 0x26, 0x1E) },
    { "mid_laner",  L"Mid Laner",  L"MID",  Gdiplus::Color(0xFF, 0xC0, 0x84, 0xFC), Gdiplus::Color(0xFF, 0x23, 0x11, 0x33) },
    { "gold_laner", L"Gold Laner", L"GOLD", Gdiplus::Color(0xFF, 0xFB, 0xBF, 0x24), Gdiplus::Color(0xFF, 0x2B, 0x20, 0x09) },
    { "exp_laner",  L"EXP Laner",  L"EXP",  Gdiplus::Color(0xFF, 0xFB, 0x92, 0x3C), Gdiplus::Color(0xFF, 0x2C, 0x16, 0x09) },
    { "roamer",     L"Roamer",     L"ROAM", Gdiplus::Color(0xFF, 0x38, 0xBD, 0xF8), Gdiplus::Color(0xFF, 0x0A, 0x22, 0x30) },
};

enum GroupMenuCmd {
    CMD_TOGGLE_FOCUS_BASE     = 1000,
    CMD_CLEAR_FOCUS_GROUPS    = 1020,
    CMD_ADD_SELECTED_BASE     = 1100,
    CMD_REMOVE_SELECTED_BASE  = 1120,
    CMD_CLEAR_SELECTED_GROUPS = 1140,
    CMD_SELECT_GROUP_BASE     = 1200,
    CMD_FILTER_ALL            = 1300,
    CMD_FILTER_GROUP_BASE     = 1301,
    CMD_ROW_TOGGLE_BATCH           = 1400,
    CMD_ROW_INSTALL_ONE            = 1401,
    CMD_AUTO_ASSIGN_GROUPS         = 1410,
    CMD_AUTO_ASSIGN_GROUPS_FORCE   = 1411,
    CMD_CONVERT_IOS_ONE            = 1420,
    CMD_CONVERT_IOS_BATCH          = 1421,
    CMD_CONVERT_IOS_GROUP_BASE     = 1430
};

enum ButtonId {
    BTN_NONE = -1,
    BTN_CLOSE = 0,
    BTN_MINIMIZE = 1,
    BTN_UPLOAD_ZIP = 2,
    BTN_UPLOAD_FOLDER = 3,
    BTN_REFRESH_GLOSSARY = 4,
    BTN_DELETE_SKIN = 5,
    BTN_TOOLBAR_GROUP = 6,
    BTN_SELECT_ALL = 7,
    BTN_CLEAR_SELECTION = 8,
    BTN_SCAN_USB = 9,
    BTN_INSTALL_SKIN = 10,
    BTN_BATCH_PATCH = 11,
    BTN_RESTORE_SKIN = 12,
    BTN_CLEAR = 13,
    BTN_TOGGLE_CURRENT = 14,
    BTN_ADD_TO_GROUP = 15,
    BTN_CONVERT_IOS = 16,
    BTN_CLEAR_SEARCH = 17,
    BTN_FILTER_ALL = 18,
    BTN_FILTER_JUNGLE = 19,
    BTN_FILTER_MID = 20,
    BTN_FILTER_GOLD = 21,
    BTN_FILTER_EXP = 22,
    BTN_FILTER_ROAMER = 23
};

struct RectButton {
    ButtonId id;
    int x, y, w, h;
    std::wstring label;
    bool primary = false;
    bool danger = false;
    bool accent_green = false;
    bool accent_blue = false;
    bool accent_purple = false;
    bool is_filter_tab = false;
    bool tab_active = false;
    int role_idx = -1;
};

struct GlossaryItem {
    std::wstring pack_id;
    std::wstring name;
    std::wstring hero;
    std::wstring skin;
    std::wstring version;
    std::wstring asset_count;
    std::wstring total_bytes;
    std::wstring preview_relpath;
    std::wstring preview_abspath;
    std::wstring search_blob;
    unsigned int group_mask = 0;
    bool selected = false;
};

struct AppState {
    std::vector<GlossaryItem> glossary;
    std::vector<int> filtered_indices;
    std::wstring search_query;
    int active_group_filter = -1;   // -1 = all, 0..4 = RoleGroupIdx
    int selected_glossary_idx = -1; // index into glossary
    int scroll_offset = 0;          // index into filtered_indices
    bool dragging_scroll = false;
    std::vector<std::wstring> log_lines;
    std::wstring status_text = L"READY";
    Gdiplus::Color status_color = Theme::AccentGreen;
    bool is_busy = false;
    HANDLE active_process = NULL;
    int hovered_btn = BTN_NONE;
    std::mutex mtx;
    int width = 1160;
    int height = 700;
};

static const int kVisibleRows = 8;
static const int kGroupBarY = 132;
static const int kGroupBarH = 24;
static const int kSearchBoxX = 28;
static const int kSearchBoxY = 162;
static const int kSearchBoxW = 468;
static const int kSearchBoxH = 26;
static const int kRowStartY = 194;
static const int kRowHeight = 52;
static const int kRowPitch = 56;
static const int kScrollTrackX = 500;
static const int kScrollTrackW = 8;
static const size_t kMaxPreviewCache = 64;

static AppState g_state;
static HWND g_hwnd = nullptr;
static std::map<std::wstring, std::shared_ptr<Gdiplus::Image>> g_preview_cache;
static std::deque<std::wstring> g_preview_lru;
static std::mutex g_cache_mtx;

static std::wstring ToLowerWide(const std::wstring& s) {
    std::wstring out = s;
    for (auto& ch : out) ch = (wchar_t)towlower(ch);
    return out;
}

static std::wstring Utf8ToWide(const std::string& input) {
    if (input.empty()) return L"";
    int needed = MultiByteToWideChar(CP_UTF8, 0, input.c_str(), (int)input.size(), NULL, 0);
    std::wstring out(needed, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, input.c_str(), (int)input.size(), &out[0], needed);
    return out;
}

static std::string WideToUtf8(const std::wstring& input) {
    if (input.empty()) return "";
    int needed = WideCharToMultiByte(CP_UTF8, 0, input.c_str(), (int)input.size(), NULL, 0, NULL, NULL);
    std::string out(needed, '\0');
    WideCharToMultiByte(CP_UTF8, 0, input.c_str(), (int)input.size(), &out[0], needed, NULL, NULL);
    return out;
}

static std::wstring GetWorkDir() {
    wchar_t exe_dir[MAX_PATH];
    if (GetModuleFileNameW(NULL, exe_dir, MAX_PATH) > 0) {
        PathRemoveFileSpecW(exe_dir);
        std::wstring same_dir_work = std::wstring(exe_dir) + L"\\work";
        if (PathIsDirectoryW(same_dir_work.c_str())) {
            return same_dir_work;
        }
        wchar_t parent_work_raw[MAX_PATH];
        wchar_t parent_work[MAX_PATH];
        swprintf_s(parent_work_raw, MAX_PATH, L"%s\\..\\work", exe_dir);
        if (GetFullPathNameW(parent_work_raw, MAX_PATH, parent_work, NULL) > 0 &&
            PathIsDirectoryW(parent_work)) {
            return std::wstring(parent_work);
        }
    }

    wchar_t cwd[MAX_PATH];
    if (GetCurrentDirectoryW(MAX_PATH, cwd) > 0) {
        std::wstring cwd_work = std::wstring(cwd) + L"\\work";
        if (PathIsDirectoryW(cwd_work.c_str())) {
            return cwd_work;
        }
    }

    wchar_t path[MAX_PATH];
    if (SUCCEEDED(SHGetFolderPathW(NULL, CSIDL_LOCAL_APPDATA, NULL, 0, path))) {
        std::wstring base = std::wstring(path) + L"\\MLSkinPatcher";
        CreateDirectoryW(base.c_str(), NULL);
        return base;
    }
    return L"work";
}

static std::wstring GetWorkerExecutable() {
    wchar_t exe_dir[MAX_PATH];
    if (GetModuleFileNameW(NULL, exe_dir, MAX_PATH) > 0) {
        PathRemoveFileSpecW(exe_dir);
        std::wstring same_exe = std::wstring(exe_dir) + L"\\ml-worker.exe";
        if (PathFileExistsW(same_exe.c_str())) {
            return same_exe;
        }
        wchar_t raw_cand[MAX_PATH];
        wchar_t full_cand[MAX_PATH];
        const wchar_t* rel_candidates[] = {
            L"%s\\..\\.venv\\Scripts\\ml-worker.exe",
            L"%s\\..\\.venv\\bin\\ml-worker",
            L"%s\\.venv\\Scripts\\ml-worker.exe",
            L"%s\\.venv\\bin\\ml-worker",
        };
        for (const wchar_t* fmt : rel_candidates) {
            swprintf_s(raw_cand, MAX_PATH, fmt, exe_dir);
            if (GetFullPathNameW(raw_cand, MAX_PATH, full_cand, NULL) > 0 &&
                PathFileExistsW(full_cand)) {
                return std::wstring(full_cand);
            }
        }
    }

    wchar_t cwd[MAX_PATH];
    if (GetCurrentDirectoryW(MAX_PATH, cwd) > 0) {
        std::wstring c1 = std::wstring(cwd) + L"\\.venv\\Scripts\\ml-worker.exe";
        if (PathFileExistsW(c1.c_str())) return c1;
        std::wstring c2 = std::wstring(cwd) + L"\\.venv\\bin\\ml-worker";
        if (PathFileExistsW(c2.c_str())) return c2;
    }

    return L"ml-worker.exe";
}

static std::wstring FormatBytesMb(const std::wstring& bytes_str) {
    if (bytes_str.empty()) return L"0.00 MB";
    try {
        double b = std::stod(bytes_str);
        std::wstringstream ss;
        ss << std::fixed << std::setprecision(2) << (b / (1024.0 * 1024.0)) << L" MB";
        return ss.str();
    } catch (...) {
        return bytes_str + L" B";
    }
}

static std::wstring NormalizeWindowsPath(std::wstring p) {
    for (auto& ch : p) {
        if (ch == L'/') ch = L'\\';
    }
    return p;
}

static std::shared_ptr<Gdiplus::Image> GetCachedPreviewImage(const std::wstring& abs_path) {
    if (abs_path.empty()) return nullptr;
    std::lock_guard<std::mutex> lock(g_cache_mtx);
    auto it = g_preview_cache.find(abs_path);
    if (it != g_preview_cache.end()) {
        return it->second;
    }
    if (g_preview_lru.size() >= kMaxPreviewCache) {
        std::wstring oldest = g_preview_lru.front();
        g_preview_lru.pop_front();
        g_preview_cache.erase(oldest);
    }
    if (!PathFileExistsW(abs_path.c_str())) {
        g_preview_cache[abs_path] = nullptr;
        g_preview_lru.push_back(abs_path);
        return nullptr;
    }
    auto img = std::shared_ptr<Gdiplus::Image>(Gdiplus::Image::FromFile(abs_path.c_str()));
    if (!img || img->GetLastStatus() != Gdiplus::Ok || img->GetWidth() == 0 || img->GetHeight() == 0) {
        g_preview_cache[abs_path] = nullptr;
        g_preview_lru.push_back(abs_path);
        return nullptr;
    }
    g_preview_cache[abs_path] = img;
    g_preview_lru.push_back(abs_path);
    return img;
}

static void ClearPreviewCache() {
    std::lock_guard<std::mutex> lock(g_cache_mtx);
    g_preview_cache.clear();
    g_preview_lru.clear();
}

static int RoleIndexFromId(const std::string& raw) {
    std::string norm;
    norm.reserve(raw.size());
    for (unsigned char c : raw) {
        if (c == '-' || c == ' ') {
            if (!norm.empty() && norm.back() != '_') norm.push_back('_');
        } else if (c >= 'A' && c <= 'Z') {
            norm.push_back((char)(c - 'A' + 'a'));
        } else if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') {
            norm.push_back((char)c);
        }
    }
    while (!norm.empty() && norm.front() == '_') norm.erase(norm.begin());
    while (!norm.empty() && norm.back() == '_') norm.pop_back();

    if (norm == "jungle" || norm == "jungler" || norm == "jgl") return ROLE_JUNGLE;
    if (norm == "mid_laner" || norm == "midlaner" || norm == "mid") return ROLE_MID_LANER;
    if (norm == "gold_laner" || norm == "goldlaner" || norm == "gold") return ROLE_GOLD_LANER;
    if (norm == "exp_laner" || norm == "explaner" || norm == "exp") return ROLE_EXP_LANER;
    if (norm == "roamer" || norm == "roam") return ROLE_ROAMER;
    return -1;
}

static int CountItemGroups(unsigned int mask) {
    int count = 0;
    for (int r = 0; r < ROLE_COUNT; ++r) {
        if (mask & (1u << r)) count++;
    }
    return count;
}

static void RebuildItemSearchBlob(GlossaryItem& item) {
    std::wstring blob = item.hero + L" " + item.skin + L" " + item.pack_id + L" " + item.name;
    for (int r = 0; r < ROLE_COUNT; ++r) {
        if (item.group_mask & (1u << r)) {
            blob += L" ";
            blob += kRoleGroups[r].label;
            blob += L" ";
            blob += Utf8ToWide(kRoleGroups[r].id);
        }
    }
    item.search_blob = ToLowerWide(blob);
}

static std::array<int, ROLE_COUNT> CountGroupsLocked() {
    std::array<int, ROLE_COUNT> counts = { 0, 0, 0, 0, 0 };
    for (const auto& item : g_state.glossary) {
        for (int r = 0; r < ROLE_COUNT; ++r) {
            if (item.group_mask & (1u << r)) counts[r]++;
        }
    }
    return counts;
}

static void RebuildFilterLocked() {
    g_state.filtered_indices.clear();
    std::wstring q = ToLowerWide(g_state.search_query);
    for (int i = 0; i < (int)g_state.glossary.size(); ++i) {
        const auto& item = g_state.glossary[i];
        bool match_group = (g_state.active_group_filter < 0) ||
                           ((item.group_mask & (1u << g_state.active_group_filter)) != 0);
        bool match_search = q.empty() || (item.search_blob.find(q) != std::wstring::npos);
        if (match_group && match_search) {
            g_state.filtered_indices.push_back(i);
        }
    }
    int max_scroll = (std::max)(0, (int)g_state.filtered_indices.size() - kVisibleRows);
    if (g_state.scroll_offset > max_scroll) g_state.scroll_offset = max_scroll;
    if (g_state.scroll_offset < 0) g_state.scroll_offset = 0;

    if (g_state.filtered_indices.empty()) {
        g_state.selected_glossary_idx = -1;
    } else {
        bool still_visible = std::find(
            g_state.filtered_indices.begin(),
            g_state.filtered_indices.end(),
            g_state.selected_glossary_idx
        ) != g_state.filtered_indices.end();
        if (!still_visible) {
            g_state.selected_glossary_idx = g_state.filtered_indices[0];
        }
    }
}

static int CountQueuedLocked() {
    int count = 0;
    for (const auto& item : g_state.glossary) {
        if (item.selected) count++;
    }
    return count;
}

static std::vector<RectButton> GetButtons(
    int queued_count,
    bool has_current,
    bool current_selected,
    int current_group_count,
    bool has_search,
    int active_group_filter,
    const std::array<int, ROLE_COUNT>& group_counts
) {
    std::wstring batch_label = L"Batch Patch (" + std::to_wstring(queued_count) + L")";
    std::vector<RectButton> btns = {
        { BTN_MINIMIZE,         1072,   6,  38, 26, L"-", false, false, false, false, false, false, false, -1 },
        { BTN_CLOSE,            1116,   6,  38, 26, L"X", false, true,  false, false, false, false, false, -1 },
        { BTN_UPLOAD_ZIP,         20,  48,  92, 34, L"Upload .ZIP", false, false, false, false, false, false, false, -1 },
        { BTN_UPLOAD_FOLDER,     118,  48, 104, 34, L"Upload Folder", false, false, false, false, false, false, false, -1 },
        { BTN_REFRESH_GLOSSARY,  228,  48,  66, 34, L"Refresh", false, false, false, false, false, false, false, -1 },
        { BTN_DELETE_SKIN,       300,  48,  58, 34, L"Hapus", false, true,  false, false, false, false, false, -1 },
        { BTN_TOOLBAR_GROUP,     366,  48,  88, 34, L"Menu Grup", false, false, false, true,  false, false, false, -1 },
        { BTN_SELECT_ALL,        462,  48,  90, 34, L"Pilih Semua", false, false, false, false, false, false, false, -1 },
        { BTN_CLEAR_SELECTION,   558,  48,  84, 34, L"Reset Pilih", false, false, false, false, false, false, false, -1 },
        { BTN_SCAN_USB,          650,  48,  82, 34, L"Scan USB", false, false, false, false, false, false, false, -1 },
        { BTN_INSTALL_SKIN,      738,  48,  98, 34, L"Install 1 Skin", false, false, false, false, false, false, false, -1 },
        { BTN_BATCH_PATCH,       842,  48, 134, 34, batch_label, true,  false, false, false, false, false, false, -1 },
        { BTN_RESTORE_SKIN,      984,  48,  74, 34, L"Restore", false, true,  false, false, false, false, false, -1 },
        { BTN_CLEAR,            1064,  48,  76, 34, L"Clear Log", false, false, false, false, false, false, false, -1 },
    };

    // Role Group filter tabs inside Left Panel (X: 28..496, Y: 132..156)
    auto makeRoleTabLabel = [&](int r, const wchar_t* full_name, const wchar_t* compact_name) {
        if (group_counts[r] > 0) {
            return std::wstring(compact_name) + L" (" + std::to_wstring(group_counts[r]) + L")";
        }
        return std::wstring(full_name);
    };
    btns.push_back({ BTN_FILTER_ALL,     28, kGroupBarY, 60, kGroupBarH, L"Semua", false, false, false, false, false, true, active_group_filter == -1, -1 });
    btns.push_back({ BTN_FILTER_JUNGLE,  92, kGroupBarY, 74, kGroupBarH, makeRoleTabLabel(ROLE_JUNGLE, L"Jungle", L"Jungle"), false, false, false, false, false, true, active_group_filter == ROLE_JUNGLE, ROLE_JUNGLE });
    btns.push_back({ BTN_FILTER_MID,    170, kGroupBarY, 82, kGroupBarH, makeRoleTabLabel(ROLE_MID_LANER, L"Mid Laner", L"Mid"), false, false, false, false, false, true, active_group_filter == ROLE_MID_LANER, ROLE_MID_LANER });
    btns.push_back({ BTN_FILTER_GOLD,   256, kGroupBarY, 84, kGroupBarH, makeRoleTabLabel(ROLE_GOLD_LANER, L"Gold Laner", L"Gold"), false, false, false, false, false, true, active_group_filter == ROLE_GOLD_LANER, ROLE_GOLD_LANER });
    btns.push_back({ BTN_FILTER_EXP,    344, kGroupBarY, 78, kGroupBarH, makeRoleTabLabel(ROLE_EXP_LANER, L"EXP Laner", L"EXP"), false, false, false, false, false, true, active_group_filter == ROLE_EXP_LANER, ROLE_EXP_LANER });
    btns.push_back({ BTN_FILTER_ROAMER, 426, kGroupBarY, 70, kGroupBarH, makeRoleTabLabel(ROLE_ROAMER, L"Roamer", L"Roam"), false, false, false, false, false, true, active_group_filter == ROLE_ROAMER, ROLE_ROAMER });

    if (has_current) {
        btns.push_back({
            BTN_TOGGLE_CURRENT,
            740,
            344,
            140,
            34,
            current_selected ? L"Hapus Batch" : L"+ Batch Patch",
            false,
            current_selected,
            !current_selected,
            false,
            false,
            false,
            false,
            -1
        });
        std::wstring grp_btn_label = current_group_count > 0
            ? (L"Grup (" + std::to_wstring(current_group_count) + L")  v")
            : L"Grup Role  v";
        btns.push_back({
            BTN_ADD_TO_GROUP,
            886,
            344,
            122,
            34,
            grp_btn_label,
            false,
            false,
            false,
            true,
            false,
            false,
            false,
            -1
        });
        btns.push_back({
            BTN_CONVERT_IOS,
            1014,
            344,
            112,
            34,
            L"Convert iOS  v",
            false,
            false,
            false,
            false,
            true,
            false,
            false,
            -1
        });
    }
    if (has_search) {
        btns.push_back({
            BTN_CLEAR_SEARCH,
            kSearchBoxX + kSearchBoxW - 24,
            kSearchBoxY + 2,
            22,
            kSearchBoxH - 4,
            L"X",
            false,
            true,
            false,
            false,
            false,
            false,
            false,
            -1
        });
    }
    return btns;
}

static void AppendLog(const std::wstring& line) {
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        g_state.log_lines.push_back(line);
        if (g_state.log_lines.size() > 250) {
            g_state.log_lines.erase(g_state.log_lines.begin());
        }
    }
    if (g_hwnd) InvalidateRect(g_hwnd, NULL, FALSE);
}

static std::string ExtractJsonField(const std::string& obj, const std::string& key) {
    std::string needle = "\"" + key + "\"";
    size_t pos = obj.find(needle);
    if (pos == std::string::npos) return "";
    pos = obj.find(':', pos + needle.size());
    if (pos == std::string::npos) return "";
    pos++;
    while (pos < obj.size() && (obj[pos] == ' ' || obj[pos] == '\t' || obj[pos] == '\r' || obj[pos] == '\n')) pos++;
    if (pos >= obj.size()) return "";
    if (obj[pos] == '"') {
        pos++;
        std::string out;
        while (pos < obj.size() && obj[pos] != '"') {
            if (obj[pos] == '\\' && pos + 1 < obj.size()) {
                pos++;
                out.push_back(obj[pos]);
            } else {
                out.push_back(obj[pos]);
            }
            pos++;
        }
        return out;
    }
    size_t end = pos;
    while (end < obj.size() && obj[end] != ',' && obj[end] != '}' && obj[end] != ']' && obj[end] != '\n' && obj[end] != '\r') end++;
    std::string val = obj.substr(pos, end - pos);
    while (!val.empty() && (val.back() == ' ' || val.back() == '\t')) val.pop_back();
    return val;
}

static bool ReadUtf8FileHead(const std::wstring& path, std::string& out, DWORD max_bytes) {
    HANDLE hFile = CreateFileW(
        path.c_str(),
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        NULL,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        NULL
    );
    if (hFile == INVALID_HANDLE_VALUE) return false;
    DWORD fsize = GetFileSize(hFile, NULL);
    bool ok = false;
    if (fsize != INVALID_FILE_SIZE && fsize > 0) {
        DWORD to_read = (fsize < max_bytes) ? fsize : max_bytes;
        out.assign(to_read, '\0');
        DWORD read_bytes = 0;
        ok = ReadFile(hFile, &out[0], to_read, &read_bytes, NULL) != FALSE;
        if (ok) out.resize(read_bytes);
    }
    CloseHandle(hFile);
    return ok;
}

static bool GetFileLastWriteTick64(const std::wstring& path, ULONGLONG& out_ft) {
    WIN32_FILE_ATTRIBUTE_DATA fad;
    if (!GetFileAttributesExW(path.c_str(), GetFileExInfoStandard, &fad)) {
        return false;
    }
    out_ft = ((ULONGLONG)fad.ftLastWriteTime.dwHighDateTime << 32) |
             (ULONGLONG)fad.ftLastWriteTime.dwLowDateTime;
    return true;
}

static bool ReadUtf8File(const std::wstring& path, std::string& out) {
    HANDLE hFile = CreateFileW(
        path.c_str(),
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        NULL,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        NULL
    );
    if (hFile == INVALID_HANDLE_VALUE) return false;
    DWORD fsize = GetFileSize(hFile, NULL);
    bool ok = false;
    if (fsize != INVALID_FILE_SIZE && fsize > 0 && fsize < 128 * 1024 * 1024) {
        out.assign(fsize, '\0');
        DWORD read_bytes = 0;
        ok = ReadFile(hFile, &out[0], fsize, &read_bytes, NULL) != FALSE;
        if (ok) out.resize(read_bytes);
    }
    CloseHandle(hFile);
    return ok;
}

static bool WriteUtf8File(const std::wstring& path, const std::string& content) {
    HANDLE hFile = CreateFileW(path.c_str(), GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hFile == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    BOOL ok = WriteFile(hFile, content.data(), (DWORD)content.size(), &written, NULL);
    CloseHandle(hFile);
    return ok != FALSE && written == content.size();
}

static std::string JsonEscape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (char c : s) {
        if (c == '\\' || c == '"') {
            out.push_back('\\');
            out.push_back(c);
        } else {
            out.push_back(c);
        }
    }
    return out;
}

static std::set<std::string> LoadQueueFromDisk(bool& queue_file_present) {
    std::set<std::string> selected_ids;
    std::wstring queue_path = GetWorkDir() + L"\\glossary\\queue.json";
    std::string content;
    queue_file_present = ReadUtf8File(queue_path, content);
    if (!queue_file_present) return selected_ids;

    size_t arr_start = content.find('[');
    if (arr_start == std::string::npos) return selected_ids;
    size_t arr_end = content.find(']', arr_start);
    if (arr_end == std::string::npos) arr_end = content.size();

    size_t pos = arr_start + 1;
    while (pos < arr_end) {
        size_t q1 = content.find('"', pos);
        if (q1 == std::string::npos || q1 >= arr_end) break;
        size_t q2 = q1 + 1;
        std::string val;
        while (q2 < arr_end && content[q2] != '"') {
            if (content[q2] == '\\' && q2 + 1 < arr_end) {
                q2++;
                val.push_back(content[q2]);
            } else {
                val.push_back(content[q2]);
            }
            q2++;
        }
        if (!val.empty()) selected_ids.insert(val);
        pos = q2 + 1;
    }
    return selected_ids;
}

static void SaveQueueToDiskLocked() {
    std::wstring gloss_dir = GetWorkDir() + L"\\glossary";
    CreateDirectoryW(GetWorkDir().c_str(), NULL);
    CreateDirectoryW(gloss_dir.c_str(), NULL);

    std::vector<std::string> ids;
    for (const auto& item : g_state.glossary) {
        if (item.selected) {
            ids.push_back(WideToUtf8(item.pack_id));
        }
    }
    std::sort(ids.begin(), ids.end());

    std::ostringstream oss;
    oss << "{\n  \"schema_version\": 1,\n  \"selected_pack_ids\": [";
    for (size_t i = 0; i < ids.size(); ++i) {
        if (i == 0) oss << "\n";
        oss << "    \"" << JsonEscape(ids[i]) << "\"";
        if (i + 1 < ids.size()) oss << ",";
        oss << "\n";
    }
    if (!ids.empty()) oss << "  ";
    oss << "]\n}\n";

    WriteUtf8File(gloss_dir + L"\\queue.json", oss.str());
}

static std::vector<std::string> ExtractJsonStringArray(const std::string& content, const std::string& key, size_t start_from = 0) {
    std::vector<std::string> out;
    std::string needle = "\"" + key + "\"";
    size_t pos = start_from;
    while (pos < content.size()) {
        size_t found = content.find(needle, pos);
        if (found == std::string::npos) return out;
        size_t p = found + needle.size();
        while (p < content.size() && (content[p] == ' ' || content[p] == '\t' || content[p] == '\r' || content[p] == '\n')) p++;
        if (p < content.size() && content[p] == ':') {
            p++;
            while (p < content.size() && (content[p] == ' ' || content[p] == '\t' || content[p] == '\r' || content[p] == '\n')) p++;
            if (p < content.size() && content[p] == '[') {
                p++;
                while (p < content.size()) {
                    while (p < content.size() && (content[p] == ' ' || content[p] == '\t' || content[p] == '\r' || content[p] == '\n' || content[p] == ',')) p++;
                    if (p >= content.size() || content[p] == ']') break;
                    if (content[p] == '"') {
                        p++;
                        std::string val;
                        while (p < content.size() && content[p] != '"') {
                            if (content[p] == '\\' && p + 1 < content.size()) {
                                p++;
                                val.push_back(content[p]);
                            } else {
                                val.push_back(content[p]);
                            }
                            p++;
                        }
                        if (p < content.size() && content[p] == '"') p++;
                        if (!val.empty()) out.push_back(val);
                    } else {
                        while (p < content.size() && content[p] != ',' && content[p] != ']') p++;
                    }
                }
                return out;
            }
        }
        pos = found + needle.size();
    }
    return out;
}

static std::array<std::set<std::string>, ROLE_COUNT> LoadGroupsFromDisk(bool& groups_file_present) {
    std::array<std::set<std::string>, ROLE_COUNT> by_role;
    std::wstring groups_path = GetWorkDir() + L"\\glossary\\groups.json";
    std::string content;
    groups_file_present = ReadUtf8File(groups_path, content);
    if (!groups_file_present) return by_role;

    size_t search_start = 0;
    size_t grp_key = content.find("\"groups\"");
    if (grp_key != std::string::npos) {
        size_t brace = content.find('{', grp_key + 8);
        if (brace != std::string::npos) search_start = brace;
    }

    for (int r = 0; r < ROLE_COUNT; ++r) {
        auto ids = ExtractJsonStringArray(content, kRoleGroups[r].id, search_start);
        for (const auto& pid : ids) {
            by_role[r].insert(pid);
        }
    }
    return by_role;
}

static void SaveGroupsToDiskLocked() {
    std::wstring gloss_dir = GetWorkDir() + L"\\glossary";
    CreateDirectoryW(GetWorkDir().c_str(), NULL);
    CreateDirectoryW(gloss_dir.c_str(), NULL);

    std::array<std::vector<std::string>, ROLE_COUNT> by_role;
    for (const auto& item : g_state.glossary) {
        if (item.group_mask == 0) continue;
        std::string pid_utf8 = WideToUtf8(item.pack_id);
        for (int r = 0; r < ROLE_COUNT; ++r) {
            if (item.group_mask & (1u << r)) {
                by_role[r].push_back(pid_utf8);
            }
        }
    }
    for (int r = 0; r < ROLE_COUNT; ++r) {
        std::sort(by_role[r].begin(), by_role[r].end());
    }

    std::ostringstream oss;
    oss << "{\n  \"schema_version\": 1,\n  \"groups\": {\n";
    for (int r = 0; r < ROLE_COUNT; ++r) {
        oss << "    \"" << kRoleGroups[r].id << "\": [";
        for (size_t i = 0; i < by_role[r].size(); ++i) {
            if (i == 0) oss << "\n";
            oss << "      \"" << JsonEscape(by_role[r][i]) << "\"";
            if (i + 1 < by_role[r].size()) oss << ",";
            oss << "\n";
        }
        if (!by_role[r].empty()) oss << "    ";
        oss << "]";
        if (r + 1 < ROLE_COUNT) oss << ",";
        oss << "\n";
    }
    oss << "  }\n}\n";

    std::wstring target = gloss_dir + L"\\groups.json";
    std::wstring tmp = gloss_dir + L"\\groups.json.tmp";
    if (WriteUtf8File(tmp, oss.str())) {
        if (!MoveFileExW(tmp.c_str(), target.c_str(), MOVEFILE_REPLACE_EXISTING)) {
            WriteUtf8File(target, oss.str());
            DeleteFileW(tmp.c_str());
        }
    } else {
        WriteUtf8File(target, oss.str());
    }
}

static void ReloadGlossaryFromDisk() {
    ClearPreviewCache();
    std::wstring gloss_root = GetWorkDir() + L"\\glossary";
    std::wstring index_path = gloss_root + L"\\index.json";
    std::vector<GlossaryItem> loaded;

    bool has_queue_file = false;
    std::set<std::string> queued_ids = LoadQueueFromDisk(has_queue_file);

    bool has_groups_file = false;
    auto groups_from_disk = LoadGroupsFromDisk(has_groups_file);

    std::string content;
    if (ReadUtf8File(index_path, content)) {
        size_t entries_pos = content.find("\"entries\"");
        if (entries_pos != std::string::npos) {
            size_t arr_start = content.find('[', entries_pos);
            size_t pos = arr_start;
            while (pos != std::string::npos && pos < content.size()) {
                bool in_str = false;
                size_t obj_start = std::string::npos;
                while (pos < content.size()) {
                    char c = content[pos];
                    if (in_str) {
                        if (c == '\\' && pos + 1 < content.size()) {
                            pos += 2;
                            continue;
                        }
                        if (c == '"') in_str = false;
                    } else {
                        if (c == '"') in_str = true;
                        else if (c == '{') { obj_start = pos; break; }
                        else if (c == ']') { pos = std::string::npos; break; }
                    }
                    pos++;
                }
                if (obj_start == std::string::npos) break;

                int depth = 0;
                in_str = false;
                size_t obj_end = std::string::npos;
                for (size_t i = obj_start; i < content.size(); ++i) {
                    char c = content[i];
                    if (in_str) {
                        if (c == '\\' && i + 1 < content.size()) {
                            i++;
                            continue;
                        }
                        if (c == '"') in_str = false;
                    } else {
                        if (c == '"') in_str = true;
                        else if (c == '{') depth++;
                        else if (c == '}') {
                            depth--;
                            if (depth == 0) {
                                obj_end = i;
                                break;
                            }
                        }
                    }
                }
                if (obj_end == std::string::npos) break;

                std::string obj = content.substr(obj_start, obj_end - obj_start + 1);
                std::string pid = ExtractJsonField(obj, "pack_id");
                if (!pid.empty()) {
                    GlossaryItem item;
                    item.pack_id = Utf8ToWide(pid);
                    item.name = Utf8ToWide(ExtractJsonField(obj, "name"));
                    item.hero = Utf8ToWide(ExtractJsonField(obj, "hero"));
                    item.skin = Utf8ToWide(ExtractJsonField(obj, "skin"));
                    item.version = Utf8ToWide(ExtractJsonField(obj, "version"));
                    item.asset_count = Utf8ToWide(ExtractJsonField(obj, "asset_count"));
                    item.total_bytes = Utf8ToWide(ExtractJsonField(obj, "total_bytes"));

                    item.group_mask = 0;
                    if (has_groups_file) {
                        for (int r = 0; r < ROLE_COUNT; ++r) {
                            if (groups_from_disk[r].count(pid) > 0) {
                                item.group_mask |= (1u << r);
                            }
                        }
                    } else {
                        auto inline_groups = ExtractJsonStringArray(obj, "groups");
                        for (const auto& gstr : inline_groups) {
                            int r = RoleIndexFromId(gstr);
                            if (r >= 0) item.group_mask |= (1u << r);
                        }
                    }
                    RebuildItemSearchBlob(item);

                    std::string prev_rel = ExtractJsonField(obj, "preview_relpath");
                    if (prev_rel.empty()) {
                        std::string pack_rel = ExtractJsonField(obj, "pack_relpath");
                        if (!pack_rel.empty()) {
                            item.preview_relpath = Utf8ToWide(pack_rel) + L"/preview.png";
                            item.preview_abspath = gloss_root + L"\\" + NormalizeWindowsPath(item.preview_relpath);
                        }
                    } else {
                        item.preview_relpath = Utf8ToWide(prev_rel);
                        item.preview_abspath = gloss_root + L"\\" + NormalizeWindowsPath(item.preview_relpath);
                    }

                    if (has_queue_file) {
                        item.selected = queued_ids.count(pid) > 0;
                    } else {
                        std::string sel = ExtractJsonField(obj, "selected");
                        item.selected = (sel == "true");
                    }
                    loaded.push_back(item);
                }
                pos = obj_end + 1;
            }
        }
    }

    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        g_state.glossary = loaded;
        RebuildFilterLocked();
    }
    if (g_hwnd) InvalidateRect(g_hwnd, NULL, FALSE);
}

static void RunWorkerCommandAsync(const std::wstring& args_tail, bool reload_glossary_after) {
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        if (g_state.is_busy) return;
        g_state.is_busy = true;
        g_state.status_text = L"WORKING";
        g_state.status_color = Theme::AccentYellow;
    }
    if (g_hwnd) InvalidateRect(g_hwnd, NULL, FALSE);

    std::thread([args_tail, reload_glossary_after]() {
        std::wstring worker = GetWorkerExecutable();
        std::wstring work_dir = GetWorkDir();
        CreateDirectoryW(work_dir.c_str(), NULL);
        std::wstring result_path = work_dir + L"\\result.json";
        std::wstring log_path = work_dir + L"\\worker.log";
        std::wstring heartbeat_path = work_dir + L"\\worker.heartbeat";
        DeleteFileW(result_path.c_str());
        DeleteFileW(log_path.c_str());
        DeleteFileW(heartbeat_path.c_str());

        bool worker_exists = PathFileExistsW(worker.c_str()) != FALSE;
        bool is_win_exe = (worker.size() >= 4 && _wcsicmp(worker.c_str() + worker.size() - 4, L".exe") == 0);

        std::wstringstream cmd;
        if (worker_exists) {
            cmd << L"\"" << worker << L"\" ";
        } else {
            cmd << L"ml-worker ";
        }
        cmd << args_tail
            << L" --work \"" << work_dir << L"\""
            << L" --result \"" << result_path << L"\""
            << L" --log-file \"" << log_path << L"\""
            << L" --heartbeat-file \"" << heartbeat_path << L"\"";

        SECURITY_ATTRIBUTES sa = { sizeof(sa), NULL, TRUE };
        HANDLE hRead = NULL, hWrite = NULL;
        CreatePipe(&hRead, &hWrite, &sa, 0);
        SetHandleInformation(hRead, HANDLE_FLAG_INHERIT, 0);

        STARTUPINFOW si = { sizeof(si) };
        si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
        si.hStdOutput = hWrite;
        si.hStdError = hWrite;
        si.wShowWindow = SW_HIDE;

        PROCESS_INFORMATION pi = { 0 };
        std::wstring cmd_str = cmd.str();
        std::vector<wchar_t> cmd_buf(cmd_str.begin(), cmd_str.end());
        cmd_buf.push_back(L'\0');

        BOOL ok = CreateProcessW(NULL, cmd_buf.data(), NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi);
        CloseHandle(hWrite);

        if (!ok) {
            CloseHandle(hRead);
            AppendLog(L"[ERR] Gagal menjalankan ml-worker (" + worker + L"). Pastikan ml-worker tersedia.");
            std::lock_guard<std::mutex> lock(g_state.mtx);
            g_state.is_busy = false;
            g_state.status_text = L"ERROR";
            g_state.status_color = Theme::AccentRed;
            if (g_hwnd) InvalidateRect(g_hwnd, NULL, FALSE);
            return;
        }

        {
            std::lock_guard<std::mutex> lock(g_state.mtx);
            g_state.active_process = pi.hProcess;
        }

        auto drainLogFile = [&](size_t& file_offset, std::string& pending_file) {
            HANDLE hLog = CreateFileW(
                log_path.c_str(),
                GENERIC_READ,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                NULL,
                OPEN_EXISTING,
                FILE_ATTRIBUTE_NORMAL,
                NULL
            );
            if (hLog == INVALID_HANDLE_VALUE) return;
            DWORD fsize = GetFileSize(hLog, NULL);
            if (fsize > file_offset) {
                SetFilePointer(hLog, (LONG)file_offset, NULL, FILE_BEGIN);
                DWORD to_read = fsize - (DWORD)file_offset;
                std::string chunk(to_read, '\0');
                DWORD got = 0;
                if (ReadFile(hLog, &chunk[0], to_read, &got, NULL) && got > 0) {
                    file_offset += got;
                    pending_file.append(chunk.data(), got);
                    size_t pos = 0;
                    while ((pos = pending_file.find('\n')) != std::string::npos) {
                        std::string line = pending_file.substr(0, pos);
                        if (!line.empty() && line.back() == '\r') line.pop_back();
                        if (!line.empty()) AppendLog(Utf8ToWide(line));
                        pending_file.erase(0, pos + 1);
                    }
                }
            }
            CloseHandle(hLog);
        };

        size_t log_offset = 0;
        std::string pending_file;
        bool received_pipe = false;
        DWORD exit_code = 1;

        if (pi.hProcess != NULL && is_win_exe) {
            char buf[1024];
            DWORD read_bytes = 0;
            std::string pending;
            while (ReadFile(hRead, buf, sizeof(buf) - 1, &read_bytes, NULL) && read_bytes > 0) {
                received_pipe = true;
                buf[read_bytes] = '\0';
                pending.append(buf, read_bytes);
                size_t pos = 0;
                while ((pos = pending.find('\n')) != std::string::npos) {
                    std::string line = pending.substr(0, pos);
                    if (!line.empty() && line.back() == '\r') line.pop_back();
                    if (!line.empty()) AppendLog(Utf8ToWide(line));
                    pending.erase(0, pos + 1);
                }
            }
            if (!pending.empty()) AppendLog(Utf8ToWide(pending));
            WaitForSingleObject(pi.hProcess, INFINITE);
            GetExitCodeProcess(pi.hProcess, &exit_code);
            if (!received_pipe) {
                drainLogFile(log_offset, pending_file);
                if (!pending_file.empty()) AppendLog(Utf8ToWide(pending_file));
            }
        } else if (pi.hProcess != NULL) {
            while (WaitForSingleObject(pi.hProcess, 60) == WAIT_TIMEOUT) {
                drainLogFile(log_offset, pending_file);
            }
            drainLogFile(log_offset, pending_file);
            if (!pending_file.empty()) {
                if (pending_file.back() == '\r') pending_file.pop_back();
                if (!pending_file.empty()) AppendLog(Utf8ToWide(pending_file));
            }
            if (!GetExitCodeProcess(pi.hProcess, &exit_code)) {
                exit_code = 1;
            }
        } else {
            // Wine executes native Linux binaries detached (pi.hProcess == NULL):
            // tail --log-file live, monitor --heartbeat-file liveness, and wait for
            // atomic --result file completion without a hard total wall-clock cap.
            const ULONGLONG kStartupTimeoutMs = 60000ULL;
            const ULONGLONG kIdleTimeoutMs = 300000ULL;
            const ULONGLONG kCrashGraceMs = 3000ULL;

            ULONGLONG start_tick = GetTickCount64();
            ULONGLONG last_activity_tick = start_tick;
            ULONGLONG last_hb_ft = 0;
            ULONGLONG heartbeat_gone_tick = 0;
            bool seen_any_activity = false;
            bool seen_heartbeat = false;
            bool result_ready = false;
            bool worker_crashed = false;

            while (true) {
                size_t prev_offset = log_offset;
                drainLogFile(log_offset, pending_file);
                ULONGLONG now = GetTickCount64();
                if (log_offset > prev_offset) {
                    last_activity_tick = now;
                    seen_any_activity = true;
                }
                if (PathFileExistsW(result_path.c_str())) {
                    Sleep(40);
                    drainLogFile(log_offset, pending_file);
                    result_ready = true;
                    break;
                }
                ULONGLONG hb_ft = 0;
                if (GetFileLastWriteTick64(heartbeat_path, hb_ft)) {
                    if (!seen_heartbeat || hb_ft != last_hb_ft) {
                        last_hb_ft = hb_ft;
                        last_activity_tick = now;
                    }
                    seen_heartbeat = true;
                    seen_any_activity = true;
                    heartbeat_gone_tick = 0;
                } else if (seen_heartbeat) {
                    if (heartbeat_gone_tick == 0) {
                        heartbeat_gone_tick = now;
                    } else if (now - heartbeat_gone_tick >= kCrashGraceMs) {
                        if (PathFileExistsW(result_path.c_str())) {
                            Sleep(40);
                            drainLogFile(log_offset, pending_file);
                            result_ready = true;
                        } else {
                            worker_crashed = true;
                        }
                        break;
                    }
                }
                ULONGLONG limit = seen_any_activity ? kIdleTimeoutMs : kStartupTimeoutMs;
                if (now - last_activity_tick >= limit) {
                    break;
                }
                Sleep(60);
            }
            if (!pending_file.empty()) {
                if (pending_file.back() == '\r') pending_file.pop_back();
                if (!pending_file.empty()) AppendLog(Utf8ToWide(pending_file));
            }
            if (result_ready) {
                std::string res_json;
                if (ReadUtf8FileHead(result_path, res_json, 8192)) {
                    std::string ok_val = ExtractJsonField(res_json, "ok");
                    exit_code = (ok_val == "true") ? 0 : 1;
                }
            } else if (worker_crashed) {
                AppendLog(L"[ERR] Worker berhenti tak terduga sebelum selesai.");
                exit_code = 1;
            } else {
                AppendLog(L"[ERR] Timeout: worker tidak merespons (tidak ada aktivitas/heartbeat).");
                exit_code = 1;
            }
        }

        CloseHandle(hRead);
        if (pi.hProcess != NULL) CloseHandle(pi.hProcess);
        if (pi.hThread != NULL) CloseHandle(pi.hThread);

        if (reload_glossary_after) {
            ReloadGlossaryFromDisk();
        }

        {
            std::lock_guard<std::mutex> lock(g_state.mtx);
            g_state.active_process = NULL;
            g_state.is_busy = false;
            if (exit_code == 0) {
                g_state.status_text = L"READY";
                g_state.status_color = Theme::AccentGreen;
            } else {
                g_state.status_text = L"ERROR";
                g_state.status_color = Theme::AccentRed;
            }
        }
        if (g_hwnd) InvalidateRect(g_hwnd, NULL, FALSE);
    }).detach();
}

static void UploadZipToGlossary(HWND hwnd) {
    wchar_t file_buf[MAX_PATH] = { 0 };
    OPENFILENAMEW ofn = { sizeof(ofn) };
    ofn.hwndOwner = hwnd;
    ofn.lpstrFilter = L"Skin Pack ZIP (*.zip)\0*.zip\0All Files (*.*)\0*.*\0";
    ofn.lpstrFile = file_buf;
    ofn.nMaxFile = MAX_PATH;
    ofn.lpstrTitle = L"Upload Skin Pack (.zip) ke Glossary";
    ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST;
    if (GetOpenFileNameW(&ofn)) {
        std::wstring args = L"glossary add --source \"" + std::wstring(file_buf) + L"\" --overwrite";
        AppendLog(L"[INFO] Mengupload ZIP ke Skin Glossary...");
        RunWorkerCommandAsync(args, true);
    }
}

static void UploadFolderToGlossary(HWND hwnd) {
    BROWSEINFOW bi = { 0 };
    bi.hwndOwner = hwnd;
    bi.lpszTitle = L"Upload Folder Skin Pack ke Glossary";
    bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
    LPITEMIDLIST pidl = SHBrowseForFolderW(&bi);
    if (pidl) {
        wchar_t path[MAX_PATH];
        if (SHGetPathFromIDListW(pidl, path)) {
            std::wstring args = L"glossary add --source \"" + std::wstring(path) + L"\" --overwrite";
            AppendLog(L"[INFO] Mengupload folder ke Skin Glossary...");
            RunWorkerCommandAsync(args, true);
        }
        CoTaskMemFree(pidl);
    }
}

static std::wstring PromptSaveIosZip(HWND hwnd, const std::wstring& default_filename) {
    std::wstring ios_dir = GetWorkDir() + L"\\ios_exports";
    CreateDirectoryW(GetWorkDir().c_str(), NULL);
    CreateDirectoryW(ios_dir.c_str(), NULL);

    wchar_t file_buf[MAX_PATH] = { 0 };
    std::wstring safe_name;
    for (wchar_t ch : default_filename) {
        if (ch == L'\\' || ch == L'/' || ch == L':' || ch == L'*' || ch == L'?' ||
            ch == L'"' || ch == L'<' || ch == L'>' || ch == L'|') {
            safe_name.push_back(L'_');
        } else {
            safe_name.push_back(ch);
        }
    }
    wcsncpy(file_buf, safe_name.c_str(), MAX_PATH - 1);

    OPENFILENAMEW ofn = { sizeof(ofn) };
    ofn.hwndOwner = hwnd;
    ofn.lpstrFilter = L"iOS Skin Pack ZIP (*.zip)\0*.zip\0All Files (*.*)\0*.*\0";
    ofn.lpstrFile = file_buf;
    ofn.nMaxFile = MAX_PATH;
    ofn.lpstrInitialDir = ios_dir.c_str();
    ofn.lpstrDefExt = L"zip";
    ofn.lpstrTitle = L"Simpan Hasil Auto-Convert iOS (.zip)";
    ofn.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST;
    if (GetSaveFileNameW(&ofn)) {
        return std::wstring(file_buf);
    }
    return L"";
}

static void LaunchConvertIosSingle(HWND hwnd, const std::wstring& pack_id) {
    if (pack_id.empty()) {
        AppendLog(L"[ERR] Pilih skin terlebih dahulu untuk di-convert ke iOS.");
        return;
    }
    std::wstring out_zip = PromptSaveIosZip(hwnd, pack_id + L"_ios.zip");
    if (out_zip.empty()) return;
    AppendLog(L"[INFO] Memulai Auto-Convert Android -> iOS untuk " + pack_id + L"...");
    RunWorkerCommandAsync(L"convert-ios --pack-id \"" + pack_id + L"\" --out \"" + out_zip + L"\"", false);
}

static void LaunchConvertIosSelected(HWND hwnd) {
    int count = 0;
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        SaveQueueToDiskLocked();
        count = CountQueuedLocked();
    }
    if (count <= 0) {
        AppendLog(L"[ERR] Belum ada skin yang dicentang untuk Batch Convert iOS.");
        return;
    }
    std::wstring out_zip = PromptSaveIosZip(hwnd, L"batch_" + std::to_wstring(count) + L"_skins_ios.zip");
    if (out_zip.empty()) return;
    AppendLog(L"[INFO] Memulai Auto-Convert iOS untuk " + std::to_wstring(count) + L" skin terpilih...");
    RunWorkerCommandAsync(L"convert-ios --selected --allow-override --out \"" + out_zip + L"\"", false);
}

static void LaunchConvertIosGroup(HWND hwnd, int role_idx) {
    if (role_idx < 0 || role_idx >= ROLE_COUNT) return;
    int count = 0;
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        SaveGroupsToDiskLocked();
        count = CountGroupsLocked()[role_idx];
    }
    if (count <= 0) {
        AppendLog(L"[ERR] Grup " + std::wstring(kRoleGroups[role_idx].label) + L" masih kosong.");
        return;
    }
    std::wstring role_id_w = Utf8ToWide(kRoleGroups[role_idx].id);
    std::wstring out_zip = PromptSaveIosZip(hwnd, role_id_w + L"_ios.zip");
    if (out_zip.empty()) return;
    AppendLog(L"[INFO] Memulai Auto-Convert iOS grup " + std::wstring(kRoleGroups[role_idx].label) +
              L" (" + std::to_wstring(count) + L" skin)...");
    RunWorkerCommandAsync(L"convert-ios --group " + role_id_w + L" --allow-override --out \"" + out_zip + L"\"", false);
}

static void ShowConvertIosMenu(HWND hwnd, int clientX, int clientY) {
    bool has_focus = false;
    std::wstring focus_pack_id;
    std::wstring focus_label;
    int queued_count = 0;
    std::array<int, ROLE_COUNT> group_counts = { 0, 0, 0, 0, 0 };
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        queued_count = CountQueuedLocked();
        group_counts = CountGroupsLocked();
        if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < (int)g_state.glossary.size()) {
            const auto& cur = g_state.glossary[g_state.selected_glossary_idx];
            has_focus = true;
            focus_pack_id = cur.pack_id;
            focus_label = cur.hero + L" - " + cur.skin;
        }
    }

    HMENU hMenu = CreatePopupMenu();
    if (!hMenu) return;

    AppendMenuW(hMenu, MF_STRING | MF_DISABLED | MF_GRAYED, 0, L"Auto-Convert Android -> iPhone / iOS (.zip)");
    if (has_focus) {
        std::wstring one_lbl = L"Convert Skin Ini: " + focus_label;
        if (one_lbl.size() > 48) one_lbl = one_lbl.substr(0, 45) + L"...";
        AppendMenuW(hMenu, MF_STRING, CMD_CONVERT_IOS_ONE, one_lbl.c_str());
    }
    std::wstring batch_lbl = L"Convert Batch Terpilih (" + std::to_wstring(queued_count) + L" skin) -> iOS";
    AppendMenuW(hMenu, MF_STRING | (queued_count == 0 ? (MF_DISABLED | MF_GRAYED) : 0), CMD_CONVERT_IOS_BATCH, batch_lbl.c_str());

    AppendMenuW(hMenu, MF_SEPARATOR, 0, NULL);
    HMENU hGrpIos = CreatePopupMenu();
    for (int r = 0; r < ROLE_COUNT; ++r) {
        UINT f = MF_STRING | (group_counts[r] == 0 ? (MF_DISABLED | MF_GRAYED) : 0);
        std::wstring lbl = std::wstring(kRoleGroups[r].label) + L" (" + std::to_wstring(group_counts[r]) + L" skin)";
        AppendMenuW(hGrpIos, f, CMD_CONVERT_IOS_GROUP_BASE + r, lbl.c_str());
    }
    AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hGrpIos, L"Convert Grup Role -> iOS (.zip)");

    POINT pt = { clientX, clientY };
    ClientToScreen(hwnd, &pt);
    SetForegroundWindow(hwnd);
    UINT cmd = (UINT)TrackPopupMenuEx(
        hMenu,
        TPM_RETURNCMD | TPM_LEFTALIGN | TPM_TOPALIGN | TPM_NONOTIFY,
        pt.x,
        pt.y,
        hwnd,
        NULL
    );
    DestroyMenu(hMenu);

    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        g_state.hovered_btn = BTN_NONE;
    }

    if (cmd == CMD_CONVERT_IOS_ONE) {
        LaunchConvertIosSingle(hwnd, focus_pack_id);
    } else if (cmd == CMD_CONVERT_IOS_BATCH) {
        LaunchConvertIosSelected(hwnd);
    } else if (cmd >= CMD_CONVERT_IOS_GROUP_BASE && cmd < CMD_CONVERT_IOS_GROUP_BASE + ROLE_COUNT) {
        LaunchConvertIosGroup(hwnd, (int)(cmd - CMD_CONVERT_IOS_GROUP_BASE));
    }
    InvalidateRect(hwnd, NULL, FALSE);
}

static void ShowGroupMenu(HWND hwnd, int clientX, int clientY, bool include_row_actions) {
    bool has_focus = false;
    std::wstring focus_pack_id;
    std::wstring focus_label;
    unsigned int focus_mask = 0;
    bool focus_selected = false;
    int queued_count = 0;
    int total_glossary = 0;
    int active_filter = -1;
    std::array<int, ROLE_COUNT> group_counts = { 0, 0, 0, 0, 0 };
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        total_glossary = (int)g_state.glossary.size();
        queued_count = CountQueuedLocked();
        group_counts = CountGroupsLocked();
        active_filter = g_state.active_group_filter;
        if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < total_glossary) {
            const auto& cur = g_state.glossary[g_state.selected_glossary_idx];
            has_focus = true;
            focus_pack_id = cur.pack_id;
            focus_label = cur.hero + L" - " + cur.skin;
            focus_mask = cur.group_mask;
            focus_selected = cur.selected;
        }
    }

    HMENU hMenu = CreatePopupMenu();
    if (!hMenu) return;

    if (has_focus) {
        std::wstring hdr = L"Atur Grup: " + focus_label;
        if (hdr.size() > 44) hdr = hdr.substr(0, 41) + L"...";
        AppendMenuW(hMenu, MF_STRING | MF_DISABLED | MF_GRAYED, 0, hdr.c_str());
        for (int r = 0; r < ROLE_COUNT; ++r) {
            UINT flags = MF_STRING | ((focus_mask & (1u << r)) ? MF_CHECKED : MF_UNCHECKED);
            AppendMenuW(hMenu, flags, CMD_TOGGLE_FOCUS_BASE + r, kRoleGroups[r].label);
        }
        UINT clear_flags = MF_STRING | (focus_mask == 0 ? (MF_DISABLED | MF_GRAYED) : 0);
        AppendMenuW(hMenu, clear_flags, CMD_CLEAR_FOCUS_GROUPS, L"Hapus Skin Ini dari Semua Grup");
    } else {
        AppendMenuW(hMenu, MF_STRING | MF_DISABLED | MF_GRAYED, 0, L"Pilih skin terlebih dahulu untuk atur grup");
    }

    if (include_row_actions && has_focus) {
        AppendMenuW(hMenu, MF_SEPARATOR, 0, NULL);
        AppendMenuW(
            hMenu,
            MF_STRING,
            CMD_ROW_TOGGLE_BATCH,
            focus_selected ? L"Keluarkan dari Batch Patch" : L"Tambahkan ke Batch Patch"
        );
        AppendMenuW(hMenu, MF_STRING, CMD_ROW_INSTALL_ONE, L"Install 1 Skin Ini");
        AppendMenuW(hMenu, MF_STRING, CMD_CONVERT_IOS_ONE, L"Auto-Convert Skin Ini -> iOS (.zip)");
    }

    if (queued_count > 0) {
        AppendMenuW(hMenu, MF_SEPARATOR, 0, NULL);
        HMENU hAddBatch = CreatePopupMenu();
        HMENU hRemBatch = CreatePopupMenu();
        for (int r = 0; r < ROLE_COUNT; ++r) {
            AppendMenuW(hAddBatch, MF_STRING, CMD_ADD_SELECTED_BASE + r, kRoleGroups[r].label);
            AppendMenuW(hRemBatch, MF_STRING, CMD_REMOVE_SELECTED_BASE + r, kRoleGroups[r].label);
        }
        AppendMenuW(hRemBatch, MF_SEPARATOR, 0, NULL);
        AppendMenuW(hRemBatch, MF_STRING, CMD_CLEAR_SELECTED_GROUPS, L"Semua Grup");

        std::wstring add_lbl = L"Tambahkan " + std::to_wstring(queued_count) + L" Skin Terpilih ke Grup";
        std::wstring rem_lbl = L"Keluarkan " + std::to_wstring(queued_count) + L" Skin Terpilih dari Grup";
        AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hAddBatch, add_lbl.c_str());
        AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hRemBatch, rem_lbl.c_str());
    }

    if (!include_row_actions) {
        AppendMenuW(hMenu, MF_SEPARATOR, 0, NULL);

        HMENU hSelectGrp = CreatePopupMenu();
        for (int r = 0; r < ROLE_COUNT; ++r) {
            UINT f = MF_STRING | (group_counts[r] == 0 ? (MF_DISABLED | MF_GRAYED) : 0);
            std::wstring lbl = std::wstring(kRoleGroups[r].label) + L" (" + std::to_wstring(group_counts[r]) + L")";
            AppendMenuW(hSelectGrp, f, CMD_SELECT_GROUP_BASE + r, lbl.c_str());
        }
        AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hSelectGrp, L"Pilih Semua Skin di Grup untuk Batch");

        HMENU hFilterGrp = CreatePopupMenu();
        std::wstring all_lbl = L"Semua Skin (" + std::to_wstring(total_glossary) + L")";
        AppendMenuW(hFilterGrp, MF_STRING | (active_filter == -1 ? MF_CHECKED : MF_UNCHECKED), CMD_FILTER_ALL, all_lbl.c_str());
        AppendMenuW(hFilterGrp, MF_SEPARATOR, 0, NULL);
        for (int r = 0; r < ROLE_COUNT; ++r) {
            std::wstring lbl = std::wstring(kRoleGroups[r].label) + L" (" + std::to_wstring(group_counts[r]) + L")";
            AppendMenuW(
                hFilterGrp,
                MF_STRING | (active_filter == r ? MF_CHECKED : MF_UNCHECKED),
                CMD_FILTER_GROUP_BASE + r,
                lbl.c_str()
            );
        }
        AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hFilterGrp, L"Filter Tampilan Grup");

        AppendMenuW(hMenu, MF_SEPARATOR, 0, NULL);
        AppendMenuW(hMenu, MF_STRING, CMD_AUTO_ASSIGN_GROUPS, L"Auto-Grup Semua Hero (Role MLBB)");
        AppendMenuW(hMenu, MF_STRING, CMD_AUTO_ASSIGN_GROUPS_FORCE, L"Auto-Grup Ulang Semua (Timpa Manual)");

        HMENU hIosGrp = CreatePopupMenu();
        for (int r = 0; r < ROLE_COUNT; ++r) {
            UINT f = MF_STRING | (group_counts[r] == 0 ? (MF_DISABLED | MF_GRAYED) : 0);
            std::wstring lbl = std::wstring(kRoleGroups[r].label) + L" (" + std::to_wstring(group_counts[r]) + L")";
            AppendMenuW(hIosGrp, f, CMD_CONVERT_IOS_GROUP_BASE + r, lbl.c_str());
        }
        AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hIosGrp, L"Auto-Convert Grup -> iOS (.zip)");
    }

    POINT pt = { clientX, clientY };
    ClientToScreen(hwnd, &pt);
    SetForegroundWindow(hwnd);
    UINT cmd = (UINT)TrackPopupMenuEx(
        hMenu,
        TPM_RETURNCMD | TPM_LEFTALIGN | TPM_TOPALIGN | TPM_NONOTIFY,
        pt.x,
        pt.y,
        hwnd,
        NULL
    );
    DestroyMenu(hMenu);

    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        g_state.hovered_btn = BTN_NONE;
    }

    if (cmd == 0) {
        InvalidateRect(hwnd, NULL, FALSE);
        return;
    }

    std::wstring log_msg;
    std::wstring install_pid;
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        auto findByPackId = [&]() -> GlossaryItem* {
            for (auto& it : g_state.glossary) {
                if (it.pack_id == focus_pack_id) return &it;
            }
            return nullptr;
        };

        if (cmd >= CMD_TOGGLE_FOCUS_BASE && cmd < CMD_TOGGLE_FOCUS_BASE + ROLE_COUNT) {
            int r = (int)(cmd - CMD_TOGGLE_FOCUS_BASE);
            if (auto* item = findByPackId()) {
                bool added = (item->group_mask & (1u << r)) == 0;
                item->group_mask ^= (1u << r);
                RebuildItemSearchBlob(*item);
                SaveGroupsToDiskLocked();
                RebuildFilterLocked();
                log_msg = L"[OK] " + item->hero + L" - " + item->skin +
                          (added ? L" ditambahkan ke grup " : L" dikeluarkan dari grup ") +
                          kRoleGroups[r].label + L".";
            }
        } else if (cmd == CMD_CLEAR_FOCUS_GROUPS) {
            if (auto* item = findByPackId()) {
                item->group_mask = 0;
                RebuildItemSearchBlob(*item);
                SaveGroupsToDiskLocked();
                RebuildFilterLocked();
                log_msg = L"[OK] " + item->hero + L" - " + item->skin + L" dihapus dari semua grup role.";
            }
        } else if (cmd >= CMD_ADD_SELECTED_BASE && cmd < CMD_ADD_SELECTED_BASE + ROLE_COUNT) {
            int r = (int)(cmd - CMD_ADD_SELECTED_BASE);
            int affected = 0;
            for (auto& item : g_state.glossary) {
                if (item.selected) {
                    item.group_mask |= (1u << r);
                    RebuildItemSearchBlob(item);
                    affected++;
                }
            }
            SaveGroupsToDiskLocked();
            RebuildFilterLocked();
            log_msg = L"[OK] " + std::to_wstring(affected) + L" skin terpilih ditambahkan ke grup " +
                      kRoleGroups[r].label + L".";
        } else if (cmd >= CMD_REMOVE_SELECTED_BASE && cmd < CMD_REMOVE_SELECTED_BASE + ROLE_COUNT) {
            int r = (int)(cmd - CMD_REMOVE_SELECTED_BASE);
            int affected = 0;
            for (auto& item : g_state.glossary) {
                if (item.selected && (item.group_mask & (1u << r))) {
                    item.group_mask &= ~(1u << r);
                    RebuildItemSearchBlob(item);
                    affected++;
                }
            }
            SaveGroupsToDiskLocked();
            RebuildFilterLocked();
            log_msg = L"[OK] " + std::to_wstring(affected) + L" skin terpilih dikeluarkan dari grup " +
                      kRoleGroups[r].label + L".";
        } else if (cmd == CMD_CLEAR_SELECTED_GROUPS) {
            int affected = 0;
            for (auto& item : g_state.glossary) {
                if (item.selected && item.group_mask != 0) {
                    item.group_mask = 0;
                    RebuildItemSearchBlob(item);
                    affected++;
                }
            }
            SaveGroupsToDiskLocked();
            RebuildFilterLocked();
            log_msg = L"[OK] " + std::to_wstring(affected) + L" skin terpilih dihapus dari semua grup role.";
        } else if (cmd >= CMD_SELECT_GROUP_BASE && cmd < CMD_SELECT_GROUP_BASE + ROLE_COUNT) {
            int r = (int)(cmd - CMD_SELECT_GROUP_BASE);
            int count = 0;
            for (auto& item : g_state.glossary) {
                if (item.group_mask & (1u << r)) {
                    item.selected = true;
                    count++;
                }
            }
            SaveQueueToDiskLocked();
            log_msg = L"[OK] Memilih " + std::to_wstring(count) + L" skin dari grup " +
                      kRoleGroups[r].label + L" untuk Batch Patch.";
        } else if (cmd == CMD_FILTER_ALL) {
            g_state.active_group_filter = -1;
            g_state.scroll_offset = 0;
            RebuildFilterLocked();
            log_msg = L"[INFO] Menampilkan semua skin.";
        } else if (cmd >= CMD_FILTER_GROUP_BASE && cmd < CMD_FILTER_GROUP_BASE + ROLE_COUNT) {
            int r = (int)(cmd - CMD_FILTER_GROUP_BASE);
            g_state.active_group_filter = r;
            g_state.scroll_offset = 0;
            RebuildFilterLocked();
            log_msg = L"[INFO] Filter grup aktif: " + std::wstring(kRoleGroups[r].label) + L".";
        } else if (cmd == CMD_ROW_TOGGLE_BATCH) {
            if (auto* item = findByPackId()) {
                item->selected = !item->selected;
                SaveQueueToDiskLocked();
                log_msg = L"[INFO] " + item->hero + L" - " + item->skin +
                          (item->selected ? L" ditambahkan ke Batch Patch." : L" dikeluarkan dari Batch Patch.");
            }
        } else if (cmd == CMD_ROW_INSTALL_ONE) {
            install_pid = focus_pack_id;
        }
    }

    if (!log_msg.empty()) AppendLog(log_msg);
    if (!install_pid.empty()) {
        RunWorkerCommandAsync(L"install --pack-id \"" + install_pid + L"\"", false);
    } else if (cmd == CMD_AUTO_ASSIGN_GROUPS) {
        {
            std::lock_guard<std::mutex> lock(g_state.mtx);
            SaveGroupsToDiskLocked();
        }
        AppendLog(L"[INFO] Menjalankan Auto-Grup Role MLBB untuk semua skin...");
        RunWorkerCommandAsync(L"glossary group auto", true);
    } else if (cmd == CMD_AUTO_ASSIGN_GROUPS_FORCE) {
        AppendLog(L"[INFO] Menjalankan Auto-Grup ulang (timpa) untuk semua skin...");
        RunWorkerCommandAsync(L"glossary group auto --overwrite", true);
    } else if (cmd == CMD_CONVERT_IOS_ONE) {
        LaunchConvertIosSingle(hwnd, focus_pack_id);
    } else if (cmd >= CMD_CONVERT_IOS_GROUP_BASE && cmd < CMD_CONVERT_IOS_GROUP_BASE + ROLE_COUNT) {
        LaunchConvertIosGroup(hwnd, (int)(cmd - CMD_CONVERT_IOS_GROUP_BASE));
    }
    InvalidateRect(hwnd, NULL, FALSE);
}

static std::unique_ptr<Gdiplus::Font> CreateFallbackFont(
    const std::vector<const wchar_t*>& families,
    float sizePt,
    INT style
) {
    for (const wchar_t* name : families) {
        Gdiplus::FontFamily fam(name);
        if (fam.GetLastStatus() == Gdiplus::Ok) {
            INT actualStyle = fam.IsStyleAvailable(style) ? style : Gdiplus::FontStyleRegular;
            auto font = std::make_unique<Gdiplus::Font>(&fam, sizePt, actualStyle, Gdiplus::UnitPoint);
            if (font->GetLastStatus() == Gdiplus::Ok) {
                return font;
            }
        }
    }
    return std::make_unique<Gdiplus::Font>(
        Gdiplus::FontFamily::GenericSansSerif(),
        sizePt,
        style,
        Gdiplus::UnitPoint
    );
}

static void DrawAspectFitImage(
    Gdiplus::Graphics& g,
    Gdiplus::Image* img,
    float boxX,
    float boxY,
    float boxW,
    float boxH
) {
    if (!img) return;
    UINT iw = img->GetWidth();
    UINT ih = img->GetHeight();
    if (iw == 0 || ih == 0) return;

    float scale = (std::min)(boxW / (float)iw, boxH / (float)ih);
    float drawW = (float)iw * scale;
    float drawH = (float)ih * scale;
    float drawX = boxX + (boxW - drawW) * 0.5f;
    float drawY = boxY + (boxH - drawH) * 0.5f;

    auto prevMode = g.GetInterpolationMode();
    g.SetInterpolationMode(Gdiplus::InterpolationModeHighQualityBicubic);
    g.DrawImage(img, Gdiplus::RectF(drawX, drawY, drawW, drawH));
    g.SetInterpolationMode(prevMode);
}

static void UpdateScrollFromMouseYLocked(int my) {
    int total_filtered = (int)g_state.filtered_indices.size();
    int max_scroll = (std::max)(0, total_filtered - kVisibleRows);
    if (max_scroll <= 0) {
        g_state.scroll_offset = 0;
        return;
    }
    int trackY = kRowStartY;
    int trackH = kVisibleRows * kRowPitch - 4;
    float ratio = (float)(my - trackY) / (float)(std::max)(1, trackH);
    if (ratio < 0.0f) ratio = 0.0f;
    if (ratio > 1.0f) ratio = 1.0f;
    g_state.scroll_offset = (int)(ratio * (float)max_scroll + 0.5f);
    if (g_state.scroll_offset > max_scroll) g_state.scroll_offset = max_scroll;
}

static void DrawUI(HDC hdc, int clientW, int clientH) {
    Gdiplus::Graphics g(hdc);
    g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
    g.SetTextRenderingHint(Gdiplus::TextRenderingHintAntiAliasGridFit);

    Gdiplus::SolidBrush bgBrush(Theme::BgCanvas);
    Gdiplus::SolidBrush cardBrush(Theme::CardSurface);
    Gdiplus::SolidBrush selectedBrush(Theme::CardSelected);
    Gdiplus::SolidBrush inputBrush(Theme::InputSurface);
    Gdiplus::SolidBrush previewBgBrush(Theme::PreviewBg);
    Gdiplus::SolidBrush whiteBrush(Theme::PrimaryWhite);
    Gdiplus::SolidBrush blackBrush(Theme::PrimaryBlack);
    Gdiplus::SolidBrush lightBrush(Theme::TextLight);
    Gdiplus::SolidBrush mutedBrush(Theme::TextMuted);
    Gdiplus::SolidBrush hoverBrush(Theme::SecondaryHoverBg);
    Gdiplus::SolidBrush greenBrush(Theme::AccentGreen);
    Gdiplus::SolidBrush greenBgBrush(Theme::AccentGreenBg);
    Gdiplus::SolidBrush redBrush(Theme::AccentRed);
    Gdiplus::SolidBrush redBgBrush(Theme::AccentRedBg);
    Gdiplus::SolidBrush blueBrush(Theme::AccentBlue);
    Gdiplus::SolidBrush blueBgBrush(Theme::AccentBlueBg);
    Gdiplus::SolidBrush purpleBrush(Theme::AccentPurple);
    Gdiplus::SolidBrush purpleBgBrush(Theme::AccentPurpleBg);
    Gdiplus::SolidBrush trackBrush(Theme::ScrollTrack);
    Gdiplus::SolidBrush thumbBrush(Theme::ScrollThumb);

    Gdiplus::Pen borderPen(Theme::BorderDark, 1.0f);
    Gdiplus::Pen hoverPen(Theme::BorderHover, 1.0f);
    Gdiplus::Pen whitePen(Theme::PrimaryWhite, 1.0f);
    Gdiplus::Pen greenPen(Theme::AccentGreen, 1.2f);
    Gdiplus::Pen redPen(Theme::AccentRed, 1.2f);
    Gdiplus::Pen bluePen(Theme::AccentBlue, 1.2f);
    Gdiplus::Pen purplePen(Theme::AccentPurple, 1.2f);
    Gdiplus::Pen checkPen(Theme::PrimaryBlack, 2.0f);

    const std::vector<const wchar_t*> sansFallbacks = {
        L"Segoe UI", L"Liberation Sans", L"DejaVu Sans", L"Arial", L"Tahoma"
    };
    const std::vector<const wchar_t*> monoFallbacks = {
        L"Consolas", L"Liberation Mono", L"DejaVu Sans Mono", L"Courier New",
        L"Segoe UI", L"Liberation Sans", L"DejaVu Sans", L"Arial"
    };
    auto fontTitle = CreateFallbackFont(sansFallbacks, 11.0f, Gdiplus::FontStyleBold);
    auto fontSub   = CreateFallbackFont(sansFallbacks, 10.0f, Gdiplus::FontStyleBold);
    auto fontLabel = CreateFallbackFont(sansFallbacks, 8.8f, Gdiplus::FontStyleBold);
    auto fontBody  = CreateFallbackFont(sansFallbacks, 8.8f, Gdiplus::FontStyleRegular);
    auto fontSmall = CreateFallbackFont(sansFallbacks, 7.6f, Gdiplus::FontStyleBold);
    auto fontMono  = CreateFallbackFont(monoFallbacks, 8.4f, Gdiplus::FontStyleRegular);

    Gdiplus::StringFormat sfClip;
    sfClip.SetTrimming(Gdiplus::StringTrimmingEllipsisCharacter);
    sfClip.SetFormatFlags(Gdiplus::StringFormatFlagsNoWrap);

    Gdiplus::StringFormat sfCenter;
    sfCenter.SetAlignment(Gdiplus::StringAlignmentCenter);
    sfCenter.SetLineAlignment(Gdiplus::StringAlignmentCenter);
    sfCenter.SetTrimming(Gdiplus::StringTrimmingEllipsisCharacter);
    sfCenter.SetFormatFlags(Gdiplus::StringFormatFlagsNoWrap);

    Gdiplus::StringFormat sfWrap;
    sfWrap.SetTrimming(Gdiplus::StringTrimmingEllipsisWord);

    int drawW = (std::max)(clientW, g_state.width);
    int drawH = (std::max)(clientH, g_state.height);
    g.FillRectangle(&bgBrush, 0, 0, drawW, drawH);
    g.DrawLine(&borderPen, 0, 38, drawW, 38);
    g.DrawString(L"MLBB Android Skin Patcher  |  Skin Glossary, Role Groups & Batch Engine v0.4.0",
                 -1, fontTitle.get(), Gdiplus::PointF(20.0f, 10.0f), &whiteBrush);

    std::vector<GlossaryItem> visible_items;
    GlossaryItem focused_item;
    bool has_current = false;
    int selected_idx = -1;
    int total_glossary = 0;
    int total_filtered = 0;
    int scroll_offset = 0;
    int active_group_filter = -1;
    std::array<int, ROLE_COUNT> group_counts = { 0, 0, 0, 0, 0 };
    std::wstring search_query;
    std::wstring status_text;
    Gdiplus::Color status_col;
    std::vector<std::wstring> logs;
    int hovered = BTN_NONE;
    int queued_count = 0;
    std::vector<int> visible_orig_indices;
    {
        std::lock_guard<std::mutex> lock(g_state.mtx);
        total_glossary = (int)g_state.glossary.size();
        total_filtered = (int)g_state.filtered_indices.size();
        selected_idx = g_state.selected_glossary_idx;
        scroll_offset = g_state.scroll_offset;
        active_group_filter = g_state.active_group_filter;
        group_counts = CountGroupsLocked();
        search_query = g_state.search_query;
        status_text = g_state.status_text;
        status_col = g_state.status_color;
        logs = g_state.log_lines;
        hovered = g_state.hovered_btn;
        queued_count = CountQueuedLocked();
        if (selected_idx >= 0 && selected_idx < total_glossary) {
            has_current = true;
            focused_item = g_state.glossary[selected_idx];
        }
        int end_idx = (std::min)(total_filtered, scroll_offset + kVisibleRows);
        for (int i = scroll_offset; i < end_idx; ++i) {
            int gi = g_state.filtered_indices[i];
            visible_orig_indices.push_back(gi);
            visible_items.push_back(g_state.glossary[gi]);
        }
    }

    bool current_selected = has_current ? focused_item.selected : false;
    int current_group_count = has_current ? CountItemGroups(focused_item.group_mask) : 0;
    bool has_search = !search_query.empty();
    auto all_buttons = GetButtons(
        queued_count,
        has_current,
        current_selected,
        current_group_count,
        has_search,
        active_group_filter,
        group_counts
    );

    auto drawOneButton = [&](const RectButton& btn) {
        bool is_hover = (hovered == btn.id);
        Gdiplus::RectF btnRect((float)btn.x, (float)btn.y, (float)btn.w, (float)btn.h);
        if (btn.is_filter_tab) {
            if (btn.tab_active) {
                if (btn.role_idx >= 0 && btn.role_idx < ROLE_COUNT) {
                    Gdiplus::SolidBrush rBg(kRoleGroups[btn.role_idx].bg);
                    Gdiplus::SolidBrush rFg(kRoleGroups[btn.role_idx].accent);
                    Gdiplus::Pen rPen(kRoleGroups[btn.role_idx].accent, 1.2f);
                    g.FillRectangle(&rBg, btn.x, btn.y, btn.w, btn.h);
                    g.DrawRectangle(&rPen, btn.x, btn.y, btn.w, btn.h);
                    g.DrawString(btn.label.c_str(), -1, fontSmall.get(), btnRect, &sfCenter, &rFg);
                } else {
                    g.FillRectangle(&selectedBrush, btn.x, btn.y, btn.w, btn.h);
                    g.DrawRectangle(&whitePen, btn.x, btn.y, btn.w, btn.h);
                    g.DrawString(btn.label.c_str(), -1, fontSmall.get(), btnRect, &sfCenter, &whiteBrush);
                }
            } else {
                g.FillRectangle(is_hover ? &hoverBrush : &cardBrush, btn.x, btn.y, btn.w, btn.h);
                g.DrawRectangle(is_hover ? &hoverPen : &borderPen, btn.x, btn.y, btn.w, btn.h);
                if (btn.role_idx >= 0 && btn.role_idx < ROLE_COUNT && group_counts[btn.role_idx] > 0) {
                    Gdiplus::SolidBrush rFg(kRoleGroups[btn.role_idx].accent);
                    g.DrawString(btn.label.c_str(), -1, fontSmall.get(), btnRect, &sfCenter, &rFg);
                } else {
                    g.DrawString(btn.label.c_str(), -1, fontSmall.get(), btnRect, &sfCenter, is_hover ? &whiteBrush : &mutedBrush);
                }
            }
            return;
        }
        if (btn.primary) {
            Gdiplus::SolidBrush primBg(is_hover ? Gdiplus::Color(0xFF, 0xDC, 0xDC, 0xDC) : Theme::PrimaryWhite);
            g.FillRectangle(&primBg, btn.x, btn.y, btn.w, btn.h);
            g.DrawString(btn.label.c_str(), -1, fontLabel.get(), btnRect, &sfCenter, &blackBrush);
        } else if (btn.accent_green) {
            g.FillRectangle(is_hover ? &hoverBrush : &greenBgBrush, btn.x, btn.y, btn.w, btn.h);
            g.DrawRectangle(&greenPen, btn.x, btn.y, btn.w, btn.h);
            g.DrawString(btn.label.c_str(), -1, fontLabel.get(), btnRect, &sfCenter, &greenBrush);
        } else if (btn.accent_blue) {
            g.FillRectangle(is_hover ? &hoverBrush : &blueBgBrush, btn.x, btn.y, btn.w, btn.h);
            g.DrawRectangle(&bluePen, btn.x, btn.y, btn.w, btn.h);
            g.DrawString(btn.label.c_str(), -1, fontLabel.get(), btnRect, &sfCenter, &blueBrush);
        } else if (btn.accent_purple) {
            g.FillRectangle(is_hover ? &hoverBrush : &purpleBgBrush, btn.x, btn.y, btn.w, btn.h);
            g.DrawRectangle(&purplePen, btn.x, btn.y, btn.w, btn.h);
            g.DrawString(btn.label.c_str(), -1, fontLabel.get(), btnRect, &sfCenter, &purpleBrush);
        } else if (btn.id == BTN_TOGGLE_CURRENT && btn.danger) {
            g.FillRectangle(is_hover ? &hoverBrush : &redBgBrush, btn.x, btn.y, btn.w, btn.h);
            g.DrawRectangle(&redPen, btn.x, btn.y, btn.w, btn.h);
            g.DrawString(btn.label.c_str(), -1, fontLabel.get(), btnRect, &sfCenter, &redBrush);
        } else {
            g.FillRectangle(is_hover ? &hoverBrush : &cardBrush, btn.x, btn.y, btn.w, btn.h);
            g.DrawRectangle(is_hover ? &hoverPen : &borderPen, btn.x, btn.y, btn.w, btn.h);
            g.DrawString(btn.label.c_str(), -1, fontLabel.get(), btnRect, &sfCenter,
                         (btn.danger && is_hover) ? &redBrush : &whiteBrush);
        }
    };

    // Draw top toolbar & window control buttons first
    for (const auto& btn : all_buttons) {
        if (!btn.is_filter_tab && btn.id != BTN_TOGGLE_CURRENT && btn.id != BTN_ADD_TO_GROUP && btn.id != BTN_CONVERT_IOS && btn.id != BTN_CLEAR_SEARCH) {
            drawOneButton(btn);
        }
    }

    // ================= LEFT PANEL: SKIN GLOSSARY (X: 20..512, Y: 96..660) =================
    g.FillRectangle(&inputBrush, 20, 96, 492, 564);
    g.DrawRectangle(&borderPen, 20, 96, 492, 564);
    g.FillRectangle(&cardBrush, 20, 96, 492, 30);
    g.DrawLine(&borderPen, 20, 126, 512, 126);
    bool is_filtered_view = has_search || active_group_filter >= 0;
    std::wstring role_suffix = (active_group_filter >= 0 && active_group_filter < ROLE_COUNT)
        ? (L" - " + std::wstring(kRoleGroups[active_group_filter].label))
        : L"";
    std::wstring gloss_hdr = L"SKIN GLOSSARY" + role_suffix + L" (" + std::to_wstring(total_filtered) +
                             (is_filtered_view ? (L"/" + std::to_wstring(total_glossary)) : L"") +
                             L" skin  |  " + std::to_wstring(queued_count) + L" dipilih)";
    g.DrawString(gloss_hdr.c_str(), -1, fontLabel.get(),
                 Gdiplus::RectF(32.0f, 104.0f, 470.0f, 18.0f), &sfClip, &whiteBrush);

    // Role Group filter tabs (X: 28..496, Y: 132..156)
    for (const auto& btn : all_buttons) {
        if (btn.is_filter_tab) drawOneButton(btn);
    }

    // Live search bar (X: 28..496, Y: 162..188)
    g.FillRectangle(&cardBrush, kSearchBoxX, kSearchBoxY, kSearchBoxW, kSearchBoxH);
    g.DrawRectangle(has_search ? &hoverPen : &borderPen, kSearchBoxX, kSearchBoxY, kSearchBoxW, kSearchBoxH);
    if (has_search) {
        std::wstring q_disp = L"Filter: " + search_query + L"_";
        g.DrawString(q_disp.c_str(), -1, fontMono.get(),
                     Gdiplus::RectF((float)kSearchBoxX + 10.0f, (float)kSearchBoxY + 5.0f, (float)kSearchBoxW - 40.0f, 18.0f),
                     &sfClip, &whiteBrush);
        for (const auto& btn : all_buttons) {
            if (btn.id == BTN_CLEAR_SEARCH) drawOneButton(btn);
        }
    } else {
        g.DrawString(L"Ketik untuk cari hero / skin / grup... (Klik kanan = Grup)", -1, fontMono.get(),
                     Gdiplus::RectF((float)kSearchBoxX + 10.0f, (float)kSearchBoxY + 5.0f, (float)kSearchBoxW - 20.0f, 18.0f),
                     &sfClip, &mutedBrush);
    }

    if (visible_items.empty()) {
        if (total_glossary == 0) {
            g.DrawString(L"Belum ada skin di glossary.", -1, fontBody.get(), Gdiplus::PointF(34.0f, 210.0f), &mutedBrush);
            g.DrawString(L"Klik 'Upload .ZIP' atau 'Upload Folder' di atas.", -1, fontBody.get(), Gdiplus::PointF(34.0f, 232.0f), &mutedBrush);
        } else if (active_group_filter >= 0 && active_group_filter < ROLE_COUNT && !has_search) {
            std::wstring empty_msg = L"Belum ada skin di grup " + std::wstring(kRoleGroups[active_group_filter].label) + L".";
            g.DrawString(empty_msg.c_str(), -1, fontBody.get(), Gdiplus::PointF(34.0f, 210.0f), &mutedBrush);
            g.DrawString(L"Buka tab 'Semua', pilih skin lalu klik 'Tambah ke Grup' / klik kanan.", -1, fontBody.get(),
                         Gdiplus::RectF(34.0f, 232.0f, 456.0f, 40.0f), &sfWrap, &mutedBrush);
        } else {
            g.DrawString(L"Tidak ada skin yang cocok dengan filter aktif.", -1, fontBody.get(), Gdiplus::PointF(34.0f, 210.0f), &mutedBrush);
            g.DrawString(L"Tekan ESC atau tombol X untuk reset filter.", -1, fontBody.get(), Gdiplus::PointF(34.0f, 232.0f), &mutedBrush);
        }
    } else {
        for (int row_slot = 0; row_slot < (int)visible_items.size(); ++row_slot) {
            int ry = kRowStartY + row_slot * kRowPitch;
            int gi = visible_orig_indices[row_slot];
            bool is_focused = (gi == selected_idx);
            const auto& item = visible_items[row_slot];

            g.FillRectangle(is_focused ? &selectedBrush : &cardBrush, 28, ry, 468, kRowHeight);
            g.DrawRectangle(is_focused ? &whitePen : &borderPen, 28, ry, 468, kRowHeight);

            // Batch checkbox (38, ry+17, 18, 18)
            int cbx = 38;
            int cby = ry + 17;
            if (item.selected) {
                g.FillRectangle(&greenBrush, cbx, cby, 18, 18);
                g.DrawLine(&checkPen, cbx + 4, cby + 9, cbx + 8, cby + 13);
                g.DrawLine(&checkPen, cbx + 8, cby + 13, cbx + 14, cby + 5);
            } else {
                g.FillRectangle(&inputBrush, cbx, cby, 18, 18);
                g.DrawRectangle(&hoverPen, cbx, cby, 18, 18);
            }

            // Row thumbnail (64, ry+4, 32, 44)
            g.FillRectangle(&previewBgBrush, 64, ry + 4, 32, 44);
            g.DrawRectangle(&borderPen, 64, ry + 4, 32, 44);
            auto thumb = GetCachedPreviewImage(item.preview_abspath);
            if (thumb) {
                DrawAspectFitImage(g, thumb.get(), 65.0f, (float)ry + 5.0f, 30.0f, 42.0f);
            } else {
                g.DrawString(L"3D", -1, fontSmall.get(), Gdiplus::RectF(64.0f, (float)ry + 4.0f, 32.0f, 44.0f), &sfCenter, &mutedBrush);
            }

            // Right-aligned badges (BATCH + Role Group pills)
            int right_cursor = 488;
            if (item.selected) {
                int bw = 56;
                right_cursor -= bw;
                g.FillRectangle(&greenBgBrush, right_cursor, ry + 16, bw, 20);
                g.DrawRectangle(&greenPen, right_cursor, ry + 16, bw, 20);
                g.DrawString(L"BATCH", -1, fontSmall.get(),
                             Gdiplus::RectF((float)right_cursor, (float)ry + 16.0f, (float)bw, 20.0f), &sfCenter, &greenBrush);
                right_cursor -= 5;
            }
            if (item.group_mask != 0) {
                std::vector<int> roles;
                for (int r = 0; r < ROLE_COUNT; ++r) {
                    if (item.group_mask & (1u << r)) roles.push_back(r);
                }
                int max_pills = item.selected ? 1 : 2;
                int extra = (int)roles.size() > max_pills ? ((int)roles.size() - max_pills) : 0;
                if (extra > 0) {
                    int ew = 28;
                    right_cursor -= ew;
                    g.FillRectangle(&cardBrush, right_cursor, ry + 17, ew, 18);
                    g.DrawRectangle(&hoverPen, right_cursor, ry + 17, ew, 18);
                    std::wstring elbl = L"+" + std::to_wstring(extra);
                    g.DrawString(elbl.c_str(), -1, fontSmall.get(),
                                 Gdiplus::RectF((float)right_cursor, (float)ry + 17.0f, (float)ew, 18.0f), &sfCenter, &lightBrush);
                    right_cursor -= 4;
                }
                int show_count = (std::min)((int)roles.size(), max_pills);
                for (int idx = show_count - 1; idx >= 0; --idx) {
                    int r = roles[idx];
                    int pw = 40;
                    right_cursor -= pw;
                    Gdiplus::SolidBrush rBg(kRoleGroups[r].bg);
                    Gdiplus::SolidBrush rFg(kRoleGroups[r].accent);
                    Gdiplus::Pen rPen(kRoleGroups[r].accent, 1.0f);
                    g.FillRectangle(&rBg, right_cursor, ry + 17, pw, 18);
                    g.DrawRectangle(&rPen, right_cursor, ry + 17, pw, 18);
                    g.DrawString(kRoleGroups[r].short_label, -1, fontSmall.get(),
                                 Gdiplus::RectF((float)right_cursor, (float)ry + 17.0f, (float)pw, 18.0f), &sfCenter, &rFg);
                    right_cursor -= 4;
                }
            }

            // Text info
            std::wstring title = item.hero + L" - " + item.skin;
            std::wstring sub = L"ID: " + item.pack_id + L"  |  " + item.asset_count + L" file";
            float textW = (std::max)(80.0f, (float)(right_cursor - 106 - 4));
            g.DrawString(title.c_str(), -1, fontLabel.get(),
                         Gdiplus::RectF(106.0f, (float)ry + 6.0f, textW, 20.0f), &sfClip, &whiteBrush);
            g.DrawString(sub.c_str(), -1, fontMono.get(),
                         Gdiplus::RectF(106.0f, (float)ry + 28.0f, textW, 18.0f), &sfClip, &mutedBrush);
        }

        // Scrollbar when more than kVisibleRows
        if (total_filtered > kVisibleRows) {
            int trackY = kRowStartY;
            int trackH = kVisibleRows * kRowPitch - 4;
            g.FillRectangle(&trackBrush, kScrollTrackX, trackY, kScrollTrackW, trackH);
            int max_scroll = total_filtered - kVisibleRows;
            int thumbH = (std::max)(26, (trackH * kVisibleRows) / total_filtered);
            int thumbY = trackY + ((trackH - thumbH) * scroll_offset) / (std::max)(1, max_scroll);
            g.FillRectangle(&thumbBrush, kScrollTrackX, thumbY, kScrollTrackW, thumbH);
        }
    }

    // ================= TOP-RIGHT PANEL: SKIN PREVIEW & DETAIL (X: 528..1140, Y: 96..396) =================
    g.FillRectangle(&inputBrush, 528, 96, 612, 300);
    g.DrawRectangle(&borderPen, 528, 96, 612, 300);
    g.FillRectangle(&cardBrush, 528, 96, 612, 30);
    g.DrawLine(&borderPen, 528, 126, 1140, 126);
    g.DrawString(L"SKIN PREVIEW & DETAIL", -1, fontLabel.get(), Gdiplus::PointF(540.0f, 104.0f), &whiteBrush);

    // Preview box (544, 138, 180, 244)
    g.FillRectangle(&previewBgBrush, 544, 138, 180, 244);
    g.DrawRectangle(&borderPen, 544, 138, 180, 244);

    if (has_current) {
        auto img = GetCachedPreviewImage(focused_item.preview_abspath);
        if (img) {
            DrawAspectFitImage(g, img.get(), 548.0f, 142.0f, 172.0f, 236.0f);
            std::wstring res_label = std::to_wstring(img->GetWidth()) + L" x " + std::to_wstring(img->GetHeight()) + L" px";
            g.DrawString(res_label.c_str(), -1, fontMono.get(),
                         Gdiplus::RectF(960.0f, 104.0f, 168.0f, 18.0f), &sfClip, &mutedBrush);
        } else {
            g.DrawString(L"Preview belum tersedia", -1, fontBody.get(),
                         Gdiplus::RectF(550.0f, 232.0f, 168.0f, 24.0f), &sfCenter, &mutedBrush);
            g.DrawString(L"(preview.png)", -1, fontMono.get(),
                         Gdiplus::RectF(550.0f, 256.0f, 168.0f, 20.0f), &sfCenter, &mutedBrush);
            g.DrawString(L"No Preview", -1, fontMono.get(),
                         Gdiplus::RectF(1030.0f, 104.0f, 98.0f, 18.0f), &sfClip, &mutedBrush);
        }

        // Metadata on right side of preview panel (X: 740..1126)
        g.DrawString(focused_item.name.c_str(), -1, fontSub.get(),
                     Gdiplus::RectF(740.0f, 138.0f, 384.0f, 38.0f), &sfWrap, &whiteBrush);

        float my = 182.0f;
        auto drawMeta = [&](const std::wstring& k, const std::wstring& v, Gdiplus::SolidBrush* valBrush) {
            g.DrawString(k.c_str(), -1, fontMono.get(), Gdiplus::PointF(740.0f, my), &mutedBrush);
            g.DrawString(v.c_str(), -1, fontBody.get(), Gdiplus::RectF(832.0f, my - 1.0f, 294.0f, 20.0f), &sfClip, valBrush);
            my += 21.0f;
        };
        drawMeta(L"Hero     :", focused_item.hero, &lightBrush);
        drawMeta(L"Skin     :", focused_item.skin, &lightBrush);
        drawMeta(L"Pack ID  :", focused_item.pack_id, &lightBrush);
        drawMeta(L"Ukuran   :", focused_item.asset_count + L" file  (" + FormatBytesMb(focused_item.total_bytes) + L")  v" + focused_item.version, &lightBrush);

        // Role Group pills row
        g.DrawString(L"Grup     :", -1, fontMono.get(), Gdiplus::PointF(740.0f, my), &mutedBrush);
        if (focused_item.group_mask == 0) {
            g.DrawString(L"Belum masuk grup", -1, fontBody.get(),
                         Gdiplus::RectF(832.0f, my - 1.0f, 294.0f, 20.0f), &sfClip, &mutedBrush);
        } else {
            bool compact = (current_group_count >= 4);
            int px = 832;
            int py = (int)my - 1;
            const int full_widths[ROLE_COUNT] = { 54, 72, 76, 70, 58 };
            for (int r = 0; r < ROLE_COUNT; ++r) {
                if ((focused_item.group_mask & (1u << r)) == 0) continue;
                int pw = compact ? 44 : full_widths[r];
                const wchar_t* lbl = compact ? kRoleGroups[r].short_label : kRoleGroups[r].label;
                if (px + pw > 1126) break;
                Gdiplus::SolidBrush rBg(kRoleGroups[r].bg);
                Gdiplus::SolidBrush rFg(kRoleGroups[r].accent);
                Gdiplus::Pen rPen(kRoleGroups[r].accent, 1.0f);
                g.FillRectangle(&rBg, px, py, pw, 18);
                g.DrawRectangle(&rPen, px, py, pw, 18);
                g.DrawString(lbl, -1, fontSmall.get(),
                             Gdiplus::RectF((float)px, (float)py, (float)pw, 18.0f), &sfCenter, &rFg);
                px += pw + 5;
            }
        }
        my += 24.0f;

        drawMeta(L"Antrean  :",
                 focused_item.selected ? L"DIPILIH UNTUK BATCH PATCH" : L"BELUM DIPILIH",
                 focused_item.selected ? &greenBrush : &mutedBrush);

        g.DrawString(L"Gunakan 'Grup Role' / klik kanan untuk role & 'Convert iOS' untuk iPhone.",
                     -1, fontMono.get(), Gdiplus::RectF(740.0f, 318.0f, 386.0f, 20.0f), &sfClip, &mutedBrush);
        for (const auto& btn : all_buttons) {
            if (btn.id == BTN_TOGGLE_CURRENT || btn.id == BTN_ADD_TO_GROUP || btn.id == BTN_CONVERT_IOS) drawOneButton(btn);
        }
    } else {
        g.DrawString(L"Pilih skin di daftar", -1, fontBody.get(),
                     Gdiplus::RectF(550.0f, 244.0f, 168.0f, 24.0f), &sfCenter, &mutedBrush);
        g.DrawString(L"Klik salah satu skin pada panel Skin Glossary di sebelah kiri untuk melihat preview, detail, dan mengatur grup role MLBB.",
                     -1, fontBody.get(), Gdiplus::RectF(740.0f, 152.0f, 380.0f, 60.0f), &sfWrap, &mutedBrush);
    }

    // ================= BOTTOM-RIGHT PANEL: CONSOLE OUTPUT (X: 528..1140, Y: 408..660) =================
    g.FillRectangle(&inputBrush, 528, 408, 612, 252);
    g.DrawRectangle(&borderPen, 528, 408, 612, 252);
    g.FillRectangle(&cardBrush, 528, 408, 612, 30);
    g.DrawLine(&borderPen, 528, 438, 1140, 438);
    g.DrawString(L">_  ml-worker console (ADB Android Engine)", -1, fontMono.get(), Gdiplus::PointF(540.0f, 416.0f), &mutedBrush);

    Gdiplus::SolidBrush statusBrush(status_col);
    g.FillEllipse(&statusBrush, 1054, 419, 8, 8);
    g.DrawString(status_text.c_str(), -1, fontLabel.get(), Gdiplus::PointF(1068.0f, 415.0f), &whiteBrush);

    size_t max_visible = 11;
    size_t start = logs.size() > max_visible ? logs.size() - max_visible : 0;
    float y = 446.0f;
    for (size_t i = start; i < logs.size(); ++i) {
        g.DrawString(logs[i].c_str(), -1, fontMono.get(),
                     Gdiplus::RectF(540.0f, y, 590.0f, 18.0f), &sfClip, &lightBrush);
        y += 19.0f;
    }

    // Footer
    std::wstring footer = L"Glossary: " + GetWorkDir() + L"\\glossary  |  Antrean Batch: " +
                          std::to_wstring(queued_count) + L" skin  |  Target: dragon2017/assets";
    g.DrawString(footer.c_str(), -1, fontBody.get(),
                 Gdiplus::RectF(20.0f, 670.0f, 1120.0f, 20.0f), &sfClip, &mutedBrush);
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
        case WM_PAINT: {
            PAINTSTRUCT ps;
            HDC hdc = BeginPaint(hwnd, &ps);
            RECT rc;
            GetClientRect(hwnd, &rc);
            int w = (std::max)((int)(rc.right - rc.left), g_state.width);
            int h = (std::max)((int)(rc.bottom - rc.top), g_state.height);
            HDC memDC = CreateCompatibleDC(hdc);
            HBITMAP memBmp = CreateCompatibleBitmap(hdc, w, h);
            HBITMAP oldBmp = (HBITMAP)SelectObject(memDC, memBmp);
            DrawUI(memDC, w, h);
            BitBlt(hdc, 0, 0, w, h, memDC, 0, 0, SRCCOPY);
            SelectObject(memDC, oldBmp);
            DeleteObject(memBmp);
            DeleteDC(memDC);
            EndPaint(hwnd, &ps);
            return 0;
        }
        case WM_CHAR: {
            wchar_t ch = (wchar_t)wParam;
            bool changed = false;
            {
                std::lock_guard<std::mutex> lock(g_state.mtx);
                if (ch == L'\b') {
                    if (!g_state.search_query.empty()) {
                        g_state.search_query.pop_back();
                        g_state.scroll_offset = 0;
                        RebuildFilterLocked();
                        changed = true;
                    }
                } else if (ch == 27) { // ESC
                    if (!g_state.search_query.empty()) {
                        g_state.search_query.clear();
                        g_state.scroll_offset = 0;
                        RebuildFilterLocked();
                        changed = true;
                    } else if (g_state.active_group_filter >= 0) {
                        g_state.active_group_filter = -1;
                        g_state.scroll_offset = 0;
                        RebuildFilterLocked();
                        changed = true;
                    }
                } else if (ch >= 33 && ch <= 126) { // printable non-space (Space toggles batch checkbox)
                    if (g_state.search_query.size() < 40) {
                        g_state.search_query.push_back(ch);
                        g_state.scroll_offset = 0;
                        RebuildFilterLocked();
                        changed = true;
                    }
                }
            }
            if (changed) InvalidateRect(hwnd, NULL, FALSE);
            return 0;
        }
        case WM_KEYDOWN: {
            std::wstring toggle_msg;
            bool changed = false;
            {
                std::lock_guard<std::mutex> lock(g_state.mtx);
                int total_f = (int)g_state.filtered_indices.size();
                if (total_f > 0) {
                    int cur_pos = 0;
                    for (int i = 0; i < total_f; ++i) {
                        if (g_state.filtered_indices[i] == g_state.selected_glossary_idx) {
                            cur_pos = i;
                            break;
                        }
                    }
                    int next_pos = cur_pos;
                    if (wParam == VK_DOWN) next_pos = (std::min)(total_f - 1, cur_pos + 1);
                    else if (wParam == VK_UP) next_pos = (std::max)(0, cur_pos - 1);
                    else if (wParam == VK_NEXT) next_pos = (std::min)(total_f - 1, cur_pos + kVisibleRows);
                    else if (wParam == VK_PRIOR) next_pos = (std::max)(0, cur_pos - kVisibleRows);
                    else if (wParam == VK_HOME) next_pos = 0;
                    else if (wParam == VK_END) next_pos = total_f - 1;
                    else if (wParam == VK_SPACE && g_state.selected_glossary_idx >= 0) {
                        auto& item = g_state.glossary[g_state.selected_glossary_idx];
                        item.selected = !item.selected;
                        SaveQueueToDiskLocked();
                        toggle_msg = L"[INFO] " + item.hero + L" - " + item.skin +
                                     (item.selected ? L" ditambahkan ke Batch Patch." : L" dikeluarkan dari Batch Patch.");
                        changed = true;
                    }
                    if (next_pos != cur_pos) {
                        g_state.selected_glossary_idx = g_state.filtered_indices[next_pos];
                        if (next_pos < g_state.scroll_offset) g_state.scroll_offset = next_pos;
                        if (next_pos >= g_state.scroll_offset + kVisibleRows) {
                            g_state.scroll_offset = next_pos - kVisibleRows + 1;
                        }
                        changed = true;
                    }
                }
            }
            if (!toggle_msg.empty()) AppendLog(toggle_msg);
            if (changed) InvalidateRect(hwnd, NULL, FALSE);
            return 0;
        }
        case WM_MOUSEWHEEL: {
            int delta = GET_WHEEL_DELTA_WPARAM(wParam);
            std::lock_guard<std::mutex> lock(g_state.mtx);
            int max_scroll = (std::max)(0, (int)g_state.filtered_indices.size() - kVisibleRows);
            if (max_scroll > 0) {
                g_state.scroll_offset += (delta > 0 ? -3 : 3);
                if (g_state.scroll_offset < 0) g_state.scroll_offset = 0;
                if (g_state.scroll_offset > max_scroll) g_state.scroll_offset = max_scroll;
                InvalidateRect(hwnd, NULL, FALSE);
            }
            return 0;
        }
        case WM_MOUSEMOVE: {
            int mx = GET_X_LPARAM(lParam);
            int my = GET_Y_LPARAM(lParam);
            {
                std::lock_guard<std::mutex> lock(g_state.mtx);
                if (g_state.dragging_scroll) {
                    UpdateScrollFromMouseYLocked(my);
                    InvalidateRect(hwnd, NULL, FALSE);
                    return 0;
                }
            }
            int queued_count = 0;
            bool has_current = false;
            bool current_selected = false;
            int current_group_count = 0;
            bool has_search = false;
            int active_group_filter = -1;
            std::array<int, ROLE_COUNT> group_counts = { 0, 0, 0, 0, 0 };
            {
                std::lock_guard<std::mutex> lock(g_state.mtx);
                queued_count = CountQueuedLocked();
                has_search = !g_state.search_query.empty();
                active_group_filter = g_state.active_group_filter;
                group_counts = CountGroupsLocked();
                if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < (int)g_state.glossary.size()) {
                    has_current = true;
                    current_selected = g_state.glossary[g_state.selected_glossary_idx].selected;
                    current_group_count = CountItemGroups(g_state.glossary[g_state.selected_glossary_idx].group_mask);
                }
            }
            int found = BTN_NONE;
            for (const auto& btn : GetButtons(
                queued_count, has_current, current_selected, current_group_count, has_search, active_group_filter, group_counts
            )) {
                if (mx >= btn.x && mx <= btn.x + btn.w && my >= btn.y && my <= btn.y + btn.h) {
                    found = btn.id;
                    break;
                }
            }
            if (found != g_state.hovered_btn) {
                g_state.hovered_btn = found;
                InvalidateRect(hwnd, NULL, FALSE);
            }
            return 0;
        }
        case WM_RBUTTONUP: {
            int mx = GET_X_LPARAM(lParam);
            int my = GET_Y_LPARAM(lParam);
            if (mx >= 28 && mx <= 496 && my >= kRowStartY && my <= kRowStartY + kVisibleRows * kRowPitch) {
                int rel_y = my - kRowStartY;
                int slot = rel_y / kRowPitch;
                int in_row_y = rel_y % kRowPitch;
                if (slot >= 0 && slot < kVisibleRows && in_row_y <= kRowHeight) {
                    bool hit = false;
                    {
                        std::lock_guard<std::mutex> lock(g_state.mtx);
                        int f_idx = g_state.scroll_offset + slot;
                        if (f_idx >= 0 && f_idx < (int)g_state.filtered_indices.size()) {
                            g_state.selected_glossary_idx = g_state.filtered_indices[f_idx];
                            hit = true;
                        }
                    }
                    if (hit) {
                        InvalidateRect(hwnd, NULL, FALSE);
                        ShowGroupMenu(hwnd, mx, my, true);
                        return 0;
                    }
                }
            }
            return 0;
        }
        case WM_LBUTTONUP: {
            std::lock_guard<std::mutex> lock(g_state.mtx);
            if (g_state.dragging_scroll) {
                g_state.dragging_scroll = false;
                ReleaseCapture();
            }
            return 0;
        }
        case WM_LBUTTONDOWN: {
            int mx = GET_X_LPARAM(lParam);
            int my = GET_Y_LPARAM(lParam);

            // Scrollbar click/drag hit zone
            if (mx >= kScrollTrackX - 4 && mx <= kScrollTrackX + kScrollTrackW + 4 &&
                my >= kRowStartY && my <= kRowStartY + kVisibleRows * kRowPitch) {
                std::lock_guard<std::mutex> lock(g_state.mtx);
                if ((int)g_state.filtered_indices.size() > kVisibleRows) {
                    g_state.dragging_scroll = true;
                    SetCapture(hwnd);
                    UpdateScrollFromMouseYLocked(my);
                    InvalidateRect(hwnd, NULL, FALSE);
                    return 0;
                }
            }

            // Check glossary row selection & checkbox toggle
            if (mx >= 28 && mx <= 496 && my >= kRowStartY && my <= kRowStartY + kVisibleRows * kRowPitch) {
                int rel_y = my - kRowStartY;
                int slot = rel_y / kRowPitch;
                int in_row_y = rel_y % kRowPitch;
                if (slot >= 0 && slot < kVisibleRows && in_row_y <= kRowHeight) {
                    std::wstring toggle_msg;
                    bool hit = false;
                    {
                        std::lock_guard<std::mutex> lock(g_state.mtx);
                        int f_idx = g_state.scroll_offset + slot;
                        if (f_idx >= 0 && f_idx < (int)g_state.filtered_indices.size()) {
                            int gi = g_state.filtered_indices[f_idx];
                            hit = true;
                            g_state.selected_glossary_idx = gi;
                            if (mx >= 30 && mx <= 60) {
                                g_state.glossary[gi].selected = !g_state.glossary[gi].selected;
                                SaveQueueToDiskLocked();
                                toggle_msg = L"[INFO] " + g_state.glossary[gi].hero + L" - " +
                                             g_state.glossary[gi].skin +
                                             (g_state.glossary[gi].selected ? L" ditambahkan ke Batch Patch." : L" dikeluarkan dari Batch Patch.");
                            }
                        }
                    }
                    if (hit) {
                        if (!toggle_msg.empty()) AppendLog(toggle_msg);
                        InvalidateRect(hwnd, NULL, FALSE);
                        return 0;
                    }
                }
            }

            int queued_count = 0;
            bool has_current = false;
            bool current_selected = false;
            int current_group_count = 0;
            bool has_search = false;
            int active_group_filter = -1;
            std::array<int, ROLE_COUNT> group_counts = { 0, 0, 0, 0, 0 };
            {
                std::lock_guard<std::mutex> lock(g_state.mtx);
                queued_count = CountQueuedLocked();
                has_search = !g_state.search_query.empty();
                active_group_filter = g_state.active_group_filter;
                group_counts = CountGroupsLocked();
                if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < (int)g_state.glossary.size()) {
                    has_current = true;
                    current_selected = g_state.glossary[g_state.selected_glossary_idx].selected;
                    current_group_count = CountItemGroups(g_state.glossary[g_state.selected_glossary_idx].group_mask);
                }
            }

            for (const auto& btn : GetButtons(
                queued_count, has_current, current_selected, current_group_count, has_search, active_group_filter, group_counts
            )) {
                if (mx >= btn.x && mx <= btn.x + btn.w && my >= btn.y && my <= btn.y + btn.h) {
                    if (btn.id == BTN_CLOSE) {
                        PostMessageW(hwnd, WM_CLOSE, 0, 0);
                    } else if (btn.id == BTN_MINIMIZE) {
                        ShowWindow(hwnd, SW_MINIMIZE);
                    } else if (btn.id == BTN_CLEAR_SEARCH) {
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            g_state.search_query.clear();
                            g_state.scroll_offset = 0;
                            RebuildFilterLocked();
                        }
                        InvalidateRect(hwnd, NULL, FALSE);
                    } else if (btn.is_filter_tab) {
                        std::wstring msg_log;
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            g_state.active_group_filter = btn.role_idx;
                            g_state.scroll_offset = 0;
                            RebuildFilterLocked();
                            if (btn.role_idx >= 0 && btn.role_idx < ROLE_COUNT) {
                                msg_log = L"[INFO] Menampilkan grup " + std::wstring(kRoleGroups[btn.role_idx].label) +
                                          L" (" + std::to_wstring(g_state.filtered_indices.size()) + L" skin).";
                            } else {
                                msg_log = L"[INFO] Menampilkan semua skin (" +
                                          std::to_wstring(g_state.filtered_indices.size()) + L" skin).";
                            }
                        }
                        if (!msg_log.empty()) AppendLog(msg_log);
                        InvalidateRect(hwnd, NULL, FALSE);
                    } else if (btn.id == BTN_TOOLBAR_GROUP || btn.id == BTN_ADD_TO_GROUP) {
                        ShowGroupMenu(hwnd, btn.x, btn.y + btn.h + 2, false);
                    } else if (btn.id == BTN_CONVERT_IOS) {
                        ShowConvertIosMenu(hwnd, btn.x, btn.y + btn.h + 2);
                    } else if (btn.id == BTN_UPLOAD_ZIP) {
                        UploadZipToGlossary(hwnd);
                    } else if (btn.id == BTN_UPLOAD_FOLDER) {
                        UploadFolderToGlossary(hwnd);
                    } else if (btn.id == BTN_REFRESH_GLOSSARY) {
                        ReloadGlossaryFromDisk();
                        AppendLog(L"[OK] Daftar Skin Glossary & preview diperbarui.");
                    } else if (btn.id == BTN_DELETE_SKIN) {
                        std::wstring pid;
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < (int)g_state.glossary.size()) {
                                pid = g_state.glossary[g_state.selected_glossary_idx].pack_id;
                            }
                        }
                        if (pid.empty()) {
                            AppendLog(L"[ERR] Pilih skin di Glossary yang ingin dihapus.");
                        } else {
                            RunWorkerCommandAsync(L"glossary remove --pack-id \"" + pid + L"\"", true);
                        }
                    } else if (btn.id == BTN_SELECT_ALL) {
                        int count = 0;
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            for (int gi : g_state.filtered_indices) {
                                g_state.glossary[gi].selected = true;
                                count++;
                            }
                            SaveQueueToDiskLocked();
                        }
                        AppendLog(L"[OK] Memilih " + std::to_wstring(count) + L" skin terlihat untuk Batch Patch.");
                        InvalidateRect(hwnd, NULL, FALSE);
                    } else if (btn.id == BTN_CLEAR_SELECTION) {
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            for (auto& item : g_state.glossary) {
                                item.selected = false;
                            }
                            SaveQueueToDiskLocked();
                        }
                        AppendLog(L"[OK] Semua pilihan Batch Patch direset.");
                        InvalidateRect(hwnd, NULL, FALSE);
                    } else if (btn.id == BTN_TOGGLE_CURRENT) {
                        std::wstring msg_log;
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < (int)g_state.glossary.size()) {
                                auto& item = g_state.glossary[g_state.selected_glossary_idx];
                                item.selected = !item.selected;
                                SaveQueueToDiskLocked();
                                msg_log = L"[INFO] " + item.hero + L" - " + item.skin +
                                          (item.selected ? L" ditambahkan ke Batch Patch." : L" dikeluarkan dari Batch Patch.");
                            }
                        }
                        if (!msg_log.empty()) AppendLog(msg_log);
                        InvalidateRect(hwnd, NULL, FALSE);
                    } else if (btn.id == BTN_SCAN_USB) {
                        RunWorkerCommandAsync(L"scan", false);
                    } else if (btn.id == BTN_INSTALL_SKIN) {
                        std::wstring pid;
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            if (g_state.selected_glossary_idx >= 0 && g_state.selected_glossary_idx < (int)g_state.glossary.size()) {
                                pid = g_state.glossary[g_state.selected_glossary_idx].pack_id;
                            }
                        }
                        if (pid.empty()) {
                            AppendLog(L"[ERR] Pilih skin di panel Skin Glossary terlebih dahulu.");
                        } else {
                            RunWorkerCommandAsync(L"install --pack-id \"" + pid + L"\"", false);
                        }
                    } else if (btn.id == BTN_BATCH_PATCH) {
                        std::vector<std::wstring> batch_ids;
                        {
                            std::lock_guard<std::mutex> lock(g_state.mtx);
                            SaveQueueToDiskLocked();
                            for (const auto& item : g_state.glossary) {
                                if (item.selected) batch_ids.push_back(item.pack_id);
                            }
                        }
                        if (batch_ids.empty()) {
                            AppendLog(L"[ERR] Belum ada skin yang dicentang untuk Batch Patch.");
                        } else {
                            AppendLog(L"[INFO] Memulai Batch Patch untuk " + std::to_wstring(batch_ids.size()) + L" skin terpilih...");
                            RunWorkerCommandAsync(L"install-batch --selected", false);
                        }
                    } else if (btn.id == BTN_RESTORE_SKIN) {
                        RunWorkerCommandAsync(L"restore", false);
                    } else if (btn.id == BTN_CLEAR) {
                        std::lock_guard<std::mutex> lock(g_state.mtx);
                        g_state.log_lines.clear();
                        InvalidateRect(hwnd, NULL, FALSE);
                    }
                    return 0;
                }
            }

            if (my <= 38) {
                ReleaseCapture();
                SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0);
            }
            return 0;
        }
        case WM_DESTROY:
            ClearPreviewCache();
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE, LPWSTR, int nCmdShow) {
    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    Gdiplus::GdiplusStartupInput gdiInput;
    ULONG_PTR gdiToken = 0;
    Gdiplus::GdiplusStartup(&gdiToken, &gdiInput, NULL);

    WNDCLASSEXW wc = { sizeof(wc) };
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInst;
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    wc.lpszClassName = L"MLSkinPatcherWin32";
    RegisterClassExW(&wc);

    g_hwnd = CreateWindowExW(
        0, wc.lpszClassName, L"MLBB Android Skin Patcher",
        WS_POPUP | WS_VISIBLE,
        CW_USEDEFAULT, CW_USEDEFAULT, g_state.width, g_state.height,
        NULL, NULL, hInst, NULL
    );

    ReloadGlossaryFromDisk();
    AppendLog(L"[INFO] MLBB Android Skin Patcher v0.4.0 siap.");
    AppendLog(L"[INFO] Gunakan tab role / 'Menu Grup' / klik kanan untuk kelompokkan skin.");

    ShowWindow(g_hwnd, nCmdShow);
    UpdateWindow(g_hwnd);

    MSG msg;
    while (GetMessageW(&msg, NULL, 0, 0)) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    ClearPreviewCache();
    Gdiplus::GdiplusShutdown(gdiToken);
    CoUninitialize();
    return 0;
}
