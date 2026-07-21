#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "xg2_texture_pack.h"

static HWND g_game_window;
static WNDPROC g_previous_window_proc;
static volatile LONG g_user_move;
static volatile LONG g_projection_log_written;
static volatile LONG g_rectangle_log_written;
static volatile LONG g_view_distance_log_written;
static int g_requested_width;
static int g_requested_height;
static int g_speed_percent = 90;
static int g_target_fps = 60;
static float g_race_draw_distance_multiplier = 1.0f;
static float g_race_fog_distance_scale = 0.2f;
static float *g_frame_step_divisor;
static float g_original_frame_step_divisor = 30.0f;
static float g_target_frame_step_divisor = 15.0f;
static volatile LONG g_high_frame_rate_enabled;
static volatile LONG g_high_rate_pulse_phase;
static volatile LONG g_race_sync_phase;
static volatile LONG g_race_worker_phase;
static volatile LONG g_smooth_effects_enabled = 1;
static int g_race_sync_message = 22;
static BOOL g_pipeline_trace_enabled;
static BOOL g_d3d9_transform_trace_enabled;
static BYTE *g_game_module;

typedef IDirect3D9 *(WINAPI *direct3d_create9_function)(UINT sdk_version);
typedef HRESULT (WINAPI *d3d9_create_device_function)(
    IDirect3D9 *direct3d,
    UINT adapter,
    D3DDEVTYPE device_type,
    HWND focus_window,
    DWORD behavior_flags,
    D3DPRESENT_PARAMETERS *presentation_parameters,
    IDirect3DDevice9 **device);
typedef HRESULT (WINAPI *d3d9_set_transform_function)(
    IDirect3DDevice9 *device,
    D3DTRANSFORMSTATETYPE state,
    const D3DMATRIX *matrix);
typedef HRESULT (WINAPI *d3d9_set_render_state_function)(
    IDirect3DDevice9 *device,
    D3DRENDERSTATETYPE state,
    DWORD value);
typedef HRESULT (WINAPI *d3d9_draw_primitive_up_function)(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT primitive_count,
    const void *vertex_data,
    UINT vertex_stride);
typedef HRESULT (WINAPI *d3d9_draw_indexed_primitive_up_function)(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT min_vertex_index,
    UINT vertex_count,
    UINT primitive_count,
    const void *index_data,
    D3DFORMAT index_format,
    const void *vertex_data,
    UINT vertex_stride);
typedef HRESULT (WINAPI *d3d9_get_fvf_function)(
    IDirect3DDevice9 *device,
    DWORD *fvf);
typedef HRESULT (WINAPI *d3d9_set_fvf_function)(
    IDirect3DDevice9 *device,
    DWORD fvf);
typedef HRESULT (WINAPI *d3d9_set_software_vertex_processing_function)(
    IDirect3DDevice9 *device,
    BOOL software);

static direct3d_create9_function g_original_direct3d_create9;
static d3d9_create_device_function g_original_d3d9_create_device;
static d3d9_set_transform_function g_original_d3d9_set_transform;
static d3d9_set_render_state_function g_original_d3d9_set_render_state;
static d3d9_draw_primitive_up_function g_original_d3d9_draw_primitive_up;
static d3d9_draw_indexed_primitive_up_function g_original_d3d9_draw_indexed_primitive_up;
static d3d9_set_fvf_function g_original_d3d9_set_fvf;
static D3DMATRIX g_last_projection_matrix;
static BOOL g_have_last_projection_matrix;
static DWORD g_last_view_transform_log_tick;
static DWORD g_last_world_transform_log_tick;
static volatile LONG g_transform_log_sequence;
static volatile LONG g_legacy_clipping_log_written;
static volatile LONG g_software_vertex_log_written;
static volatile LONG g_vertex_mode_log_written;

enum pipeline_queue {
    PIPELINE_QUEUE_MASTER,
    PIPELINE_QUEUE_RACE,
    PIPELINE_QUEUE_FRONTEND,
    PIPELINE_QUEUE_GRAPHICS,
    PIPELINE_QUEUE_COUNT
};

static volatile LONG g_pipeline_message_counts[PIPELINE_QUEUE_COUNT][32];

typedef int (__cdecl *queue_send_function)(void *queue, int *message, int flags);
static queue_send_function g_original_queue_send;

typedef int (__cdecl *projection_function)(
    int output_matrix,
    int normalization,
    float field_of_view,
    float aspect,
    float near_plane,
    float far_plane,
    float scale);

static projection_function g_original_projection;

typedef int (__cdecl *race_camera_function)(
    int camera_index,
    int distance_scale,
    int viewport,
    float field_of_view);

static race_camera_function g_original_race_camera;

typedef int (__cdecl *texture_rectangle_function)(
    int left,
    int top,
    int right,
    int bottom,
    float texture_left,
    float texture_top,
    float texture_right,
    float texture_bottom);

static texture_rectangle_function g_original_texture_rectangle;

static void write_log(const char *message)
{
    HANDLE file = CreateFileA(
        "openxg2-window.log",
        FILE_APPEND_DATA,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL,
        OPEN_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL);

    if (file == INVALID_HANDLE_VALUE) {
        return;
    }

    SYSTEMTIME time;
    char line[512];
    DWORD written;
    GetLocalTime(&time);
    int length = snprintf(
        line,
        sizeof(line),
        "%02u:%02u:%02u.%03u %s\r\n",
        time.wHour,
        time.wMinute,
        time.wSecond,
        time.wMilliseconds,
        message);
    if (length > 0) {
        WriteFile(file, line, (DWORD)length, &written, NULL);
    }
    CloseHandle(file);
}

static void write_transform_log(
    D3DTRANSFORMSTATETYPE state,
    const D3DMATRIX *matrix)
{
    const char *state_name;
    DWORD *last_tick = NULL;
    DWORD now;
    HANDLE file;
    char line[640];
    DWORD written;
    int length;

    if (!matrix) {
        return;
    }

    switch ((DWORD)state) {
    case D3DTS_PROJECTION:
        state_name = "projection";
        if (g_have_last_projection_matrix &&
            memcmp(&g_last_projection_matrix, matrix, sizeof(*matrix)) == 0) {
            return;
        }
        g_last_projection_matrix = *matrix;
        g_have_last_projection_matrix = TRUE;
        break;
    case D3DTS_VIEW:
        state_name = "view";
        last_tick = &g_last_view_transform_log_tick;
        break;
    case D3DTS_WORLD:
        state_name = "world";
        last_tick = &g_last_world_transform_log_tick;
        break;
    default:
        return;
    }

    now = GetTickCount();
    if (last_tick && now - *last_tick < 1000) {
        return;
    }
    if (last_tick) {
        *last_tick = now;
    }

    file = CreateFileA(
        "openxg2-d3d9-transforms.log",
        FILE_APPEND_DATA,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL,
        OPEN_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL);
    if (file == INVALID_HANDLE_VALUE) {
        return;
    }

    length = snprintf(
        line,
        sizeof(line),
        "%ld %s "
        "%.9g %.9g %.9g %.9g | %.9g %.9g %.9g %.9g | "
        "%.9g %.9g %.9g %.9g | %.9g %.9g %.9g %.9g\r\n",
        InterlockedIncrement(&g_transform_log_sequence),
        state_name,
        matrix->m[0][0], matrix->m[0][1], matrix->m[0][2], matrix->m[0][3],
        matrix->m[1][0], matrix->m[1][1], matrix->m[1][2], matrix->m[1][3],
        matrix->m[2][0], matrix->m[2][1], matrix->m[2][2], matrix->m[2][3],
        matrix->m[3][0], matrix->m[3][1], matrix->m[3][2], matrix->m[3][3]);
    if (length > 0) {
        WriteFile(file, line, (DWORD)length, &written, NULL);
    }
    CloseHandle(file);
}

static BOOL patch_vtable_entry(
    void *object,
    size_t index,
    void *replacement,
    void **original,
    const char *label)
{
    void ***object_vtable = (void ***)object;
    void **entry;
    DWORD old_protection;
    DWORD ignored;

    if (!object_vtable || !*object_vtable) {
        return FALSE;
    }
    entry = &(*object_vtable)[index];
    if (*entry == replacement) {
        return TRUE;
    }
    if (!*original) {
        *original = *entry;
    }
    if (!VirtualProtect(entry, sizeof(*entry), PAGE_EXECUTE_READWRITE, &old_protection)) {
        return FALSE;
    }
    InterlockedExchangePointer((PVOID volatile *)entry, replacement);
    FlushInstructionCache(GetCurrentProcess(), entry, sizeof(*entry));
    VirtualProtect(entry, sizeof(*entry), old_protection, &ignored);
    write_log(label);
    return TRUE;
}

static HRESULT WINAPI traced_d3d9_set_transform(
    IDirect3DDevice9 *device,
    D3DTRANSFORMSTATETYPE state,
    const D3DMATRIX *matrix)
{
    write_transform_log(state, matrix);
    return g_original_d3d9_set_transform(device, state, matrix);
}

static HRESULT WINAPI compatible_d3d9_set_render_state(
    IDirect3DDevice9 *device,
    D3DRENDERSTATETYPE state,
    DWORD value)
{
    if (state == D3DRS_CLIPPING && value == FALSE) {
        value = TRUE;
        if (InterlockedCompareExchange(
                &g_legacy_clipping_log_written,
                1,
                0) == 0) {
            write_log(
                "AMD/Intel compatibility: preserved D3D9 viewport clipping");
        }
    }
    return g_original_d3d9_set_render_state(device, state, value);
}

static BOOL select_legacy_vertex_processing(IDirect3DDevice9 *device, DWORD fvf)
{
    void ***object_vtable = (void ***)device;
    d3d9_set_software_vertex_processing_function set_software;
    BOOL software;

    if (!object_vtable || !*object_vtable) {
        return FALSE;
    }

    memcpy(&set_software, &(*object_vtable)[77], sizeof(set_software));
    if (!set_software) {
        return FALSE;
    }

    software = (fvf & D3DFVF_XYZRHW) == 0;
    if (SUCCEEDED(set_software(device, software)) &&
        InterlockedCompareExchange(&g_vertex_mode_log_written, 1, 0) == 0) {
        write_log(
            "AMD/Intel compatibility: mixed vertex mode, world=software transformed=hardware");
    }
    return TRUE;
}

static HRESULT WINAPI compatible_d3d9_set_fvf(
    IDirect3DDevice9 *device,
    DWORD fvf)
{
    HRESULT result = g_original_d3d9_set_fvf(device, fvf);
    if (SUCCEEDED(result)) {
        select_legacy_vertex_processing(device, fvf);
    }
    return result;
}

static HRESULT WINAPI compatible_d3d9_draw_primitive_up(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT primitive_count,
    const void *vertex_data,
    UINT vertex_stride)
{
    DWORD fvf = 0;
    void ***object_vtable = (void ***)device;
    d3d9_get_fvf_function get_fvf;
    if (object_vtable && *object_vtable) {
        memcpy(&get_fvf, &(*object_vtable)[90], sizeof(get_fvf));
        if (get_fvf) {
            get_fvf(device, &fvf);
        }
    }
    select_legacy_vertex_processing(device, fvf);
    return g_original_d3d9_draw_primitive_up(
        device,
        primitive_type,
        primitive_count,
        vertex_data,
        vertex_stride);
}

static HRESULT WINAPI compatible_d3d9_draw_indexed_primitive_up(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT min_vertex_index,
    UINT vertex_count,
    UINT primitive_count,
    const void *index_data,
    D3DFORMAT index_format,
    const void *vertex_data,
    UINT vertex_stride)
{
    DWORD fvf = 0;
    void ***object_vtable = (void ***)device;
    d3d9_get_fvf_function get_fvf;
    if (object_vtable && *object_vtable) {
        memcpy(&get_fvf, &(*object_vtable)[90], sizeof(get_fvf));
        if (get_fvf) {
            get_fvf(device, &fvf);
        }
    }
    select_legacy_vertex_processing(device, fvf);
    return g_original_d3d9_draw_indexed_primitive_up(
        device,
        primitive_type,
        min_vertex_index,
        vertex_count,
        primitive_count,
        index_data,
        index_format,
        vertex_data,
        vertex_stride);
}

static HRESULT WINAPI traced_d3d9_create_device(
    IDirect3D9 *direct3d,
    UINT adapter,
    D3DDEVTYPE device_type,
    HWND focus_window,
    DWORD behavior_flags,
    D3DPRESENT_PARAMETERS *presentation_parameters,
    IDirect3DDevice9 **device)
{
    D3DADAPTER_IDENTIFIER9 adapter_identifier;
    BOOL needs_legacy_clipping = FALSE;

    ZeroMemory(&adapter_identifier, sizeof(adapter_identifier));
    if (direct3d && SUCCEEDED(direct3d->lpVtbl->GetAdapterIdentifier(
            direct3d,
            adapter,
            0,
            &adapter_identifier))) {
        needs_legacy_clipping =
            adapter_identifier.VendorId == 0x1002 ||
            adapter_identifier.VendorId == 0x8086;
    }

    if (needs_legacy_clipping) {
        behavior_flags &= ~(D3DCREATE_HARDWARE_VERTEXPROCESSING |
            D3DCREATE_MIXED_VERTEXPROCESSING |
            D3DCREATE_SOFTWARE_VERTEXPROCESSING |
            D3DCREATE_PUREDEVICE);
        behavior_flags |= D3DCREATE_SOFTWARE_VERTEXPROCESSING;
        if (InterlockedCompareExchange(
                &g_software_vertex_log_written,
                1,
                0) == 0) {
            write_log(
                "AMD/Intel compatibility: forcing D3D9 software vertex processing");
        }
    }

    HRESULT result = g_original_d3d9_create_device(
        direct3d,
        adapter,
        device_type,
        focus_window,
        behavior_flags,
        presentation_parameters,
        device);
    if (SUCCEEDED(result) && device && *device) {
        if (needs_legacy_clipping) {
            if (!patch_vtable_entry(
                    *device,
                    57,
                    (void *)compatible_d3d9_set_render_state,
                    (void **)&g_original_d3d9_set_render_state,
                    "AMD/Intel legacy clipping compatibility hook installed")) {
                write_log(
                    "failed to install the AMD/Intel clipping compatibility hook");
            }
            if (!patch_vtable_entry(
                    *device,
                    83,
                    (void *)compatible_d3d9_draw_primitive_up,
                    (void **)&g_original_d3d9_draw_primitive_up,
                    "AMD/Intel DrawPrimitiveUP vertex-mode hook installed")) {
                write_log(
                    "failed to install the AMD/Intel DrawPrimitiveUP vertex-mode hook");
            }
            if (!patch_vtable_entry(
                    *device,
                    84,
                    (void *)compatible_d3d9_draw_indexed_primitive_up,
                    (void **)&g_original_d3d9_draw_indexed_primitive_up,
                    "AMD/Intel DrawIndexedPrimitiveUP vertex-mode hook installed")) {
                    write_log(
                    "failed to install the AMD/Intel DrawIndexedPrimitiveUP vertex-mode hook");
            }
            if (!patch_vtable_entry(
                    *device,
                    89,
                    (void *)compatible_d3d9_set_fvf,
                    (void **)&g_original_d3d9_set_fvf,
                    "AMD/Intel SetFVF vertex-mode hook installed")) {
                write_log(
                    "failed to install the AMD/Intel SetFVF vertex-mode hook");
            }
        }
        if (g_d3d9_transform_trace_enabled) {
            patch_vtable_entry(
                *device,
                44,
                (void *)traced_d3d9_set_transform,
                (void **)&g_original_d3d9_set_transform,
                "D3D9 SetTransform trace hook installed");
        }
        if (xg2_texture_pack_is_enabled() &&
            !xg2_texture_pack_hook_device(*device)) {
            write_log("failed to install the D3D9 texture-pack hook");
        }
    }
    return result;
}

static IDirect3D9 *WINAPI traced_direct3d_create9(UINT sdk_version)
{
    write_log("traced Direct3DCreate9 invoked");
    IDirect3D9 *direct3d = g_original_direct3d_create9(sdk_version);
    if (direct3d) {
        if (!patch_vtable_entry(
            direct3d,
            16,
            (void *)traced_d3d9_create_device,
            (void **)&g_original_d3d9_create_device,
            "D3D9 CreateDevice trace hook installed")) {
            write_log("failed to patch the D3D9 CreateDevice vtable entry");
        }
    } else {
        write_log("RTX Direct3DCreate9 returned no interface");
    }
    return direct3d;
}

static BOOL install_d3d9_intercept_hook(void)
{
    HMODULE wrapper;
    HMODULE d3d9;
    BYTE *image;
    IMAGE_DOS_HEADER *dos_header;
    IMAGE_NT_HEADERS *nt_headers;
    IMAGE_SECTION_HEADER *section;
    FARPROC original_proc;
    FARPROC replacement_proc;
    direct3d_create9_function replacement = traced_direct3d_create9;
    unsigned int replacements = 0;

    wrapper = GetModuleHandleA("dxwrapper.dll");
    d3d9 = GetModuleHandleA("d3d9.dll");
    if (!wrapper || !d3d9) {
        return FALSE;
    }
    original_proc = GetProcAddress(d3d9, "Direct3DCreate9");
    if (!original_proc) {
        return FALSE;
    }
    memcpy(&g_original_direct3d_create9, &original_proc, sizeof(original_proc));
    memcpy(&replacement_proc, &replacement, sizeof(replacement_proc));

    image = (BYTE *)wrapper;
    dos_header = (IMAGE_DOS_HEADER *)image;
    if (dos_header->e_magic != IMAGE_DOS_SIGNATURE) {
        return FALSE;
    }
    nt_headers = (IMAGE_NT_HEADERS *)(image + dos_header->e_lfanew);
    if (nt_headers->Signature != IMAGE_NT_SIGNATURE) {
        return FALSE;
    }

    section = IMAGE_FIRST_SECTION(nt_headers);
    for (unsigned int section_index = 0;
         section_index < nt_headers->FileHeader.NumberOfSections;
         ++section_index, ++section) {
        BYTE *section_start;
        DWORD section_size;

        if (!(section->Characteristics & IMAGE_SCN_MEM_WRITE)) {
            continue;
        }
        section_start = image + section->VirtualAddress;
        section_size = section->Misc.VirtualSize;
        for (DWORD offset = 0; offset + sizeof(FARPROC) <= section_size;
             offset += sizeof(FARPROC)) {
            FARPROC *entry;
            DWORD old_protection;
            DWORD ignored;

            entry = (FARPROC *)(section_start + offset);
            if (*entry == replacement_proc) {
                return TRUE;
            }
            if (*entry != original_proc) {
                continue;
            }
            if (!VirtualProtect(entry, sizeof(*entry), PAGE_EXECUTE_READWRITE, &old_protection)) {
                continue;
            }
            memcpy(entry, &replacement_proc, sizeof(replacement_proc));
            FlushInstructionCache(GetCurrentProcess(), entry, sizeof(*entry));
            VirtualProtect(entry, sizeof(*entry), old_protection, &ignored);
            ++replacements;
        }
    }
    if (replacements > 0) {
        char message[128];
        snprintf(
            message,
            sizeof(message),
            "redirected %u DxWrapper Direct3DCreate9 pointer(s) for extensions",
            replacements);
        write_log(message);
        return TRUE;
    }
    return FALSE;
}

static int parse_resolution_argument(const char *command_line, char option)
{
    char marker[3] = {'-', option, '\0'};
    const char *cursor = command_line;

    while ((cursor = strstr(cursor, marker)) != NULL) {
        const char previous = cursor == command_line ? ' ' : cursor[-1];
        const char first_digit = cursor[2];
        if ((previous == ' ' || previous == '\t') &&
            first_digit >= '0' && first_digit <= '9') {
            return (int)strtol(cursor + 2, NULL, 10);
        }
        cursor += 2;
    }
    return 0;
}

static void read_requested_resolution(void)
{
    const char *command_line = GetCommandLineA();
    char message[160];
    char target_fps[16];
    DWORD target_fps_length;
    char draw_distance[16];
    DWORD draw_distance_length;
    char fog_scale[16];
    DWORD fog_scale_length;
    char pipeline_trace[8];

    g_requested_width = parse_resolution_argument(command_line, 'w');
    g_requested_height = parse_resolution_argument(command_line, 'h');
    g_speed_percent = parse_resolution_argument(command_line, 's');
    if (g_speed_percent < 20 || g_speed_percent > 200) {
        g_speed_percent = 90;
    }

    target_fps_length = GetEnvironmentVariableA(
        "OPENXG2_FPS",
        target_fps,
        sizeof(target_fps));
    if (target_fps_length > 0 && target_fps_length < sizeof(target_fps)) {
        const int parsed_target = (int)strtol(target_fps, NULL, 10);
        if (parsed_target == 30 || parsed_target == 60 || parsed_target == 120) {
            g_target_fps = parsed_target;
        }
    }
    draw_distance_length = GetEnvironmentVariableA(
        "OPENXG2_DRAW_DISTANCE",
        draw_distance,
        sizeof(draw_distance));
    if (draw_distance_length > 0 && draw_distance_length < sizeof(draw_distance)) {
        const int parsed_distance = (int)strtol(draw_distance, NULL, 10);
        if (parsed_distance >= 6000 && parsed_distance <= 24000) {
            g_race_draw_distance_multiplier = (float)parsed_distance / 6000.0f;
        }
    }
    fog_scale_length = GetEnvironmentVariableA(
        "OPENXG2_FOG_SCALE",
        fog_scale,
        sizeof(fog_scale));
    if (fog_scale_length > 0 && fog_scale_length < sizeof(fog_scale)) {
        const float parsed_fog_scale = strtof(fog_scale, NULL);
        if (parsed_fog_scale >= 0.05f && parsed_fog_scale <= 0.2f) {
            g_race_fog_distance_scale = parsed_fog_scale;
        }
    }
    g_pipeline_trace_enabled =
        GetEnvironmentVariableA(
            "OPENXG2_TRACE_PIPELINE",
            pipeline_trace,
            sizeof(pipeline_trace)) > 0 &&
        pipeline_trace[0] != '0';
    if (GetFileAttributesA("openxg2-trace-pipeline.flag") != INVALID_FILE_ATTRIBUTES) {
        g_pipeline_trace_enabled = TRUE;
    }
    g_d3d9_transform_trace_enabled =
        GetFileAttributesA("openxg2-trace-d3d9.flag") != INVALID_FILE_ATTRIBUTES;
    if (g_d3d9_transform_trace_enabled) {
        DeleteFileA("openxg2-d3d9-transforms.log");
        write_log("D3D9 transform tracing requested");
    }
    if (xg2_texture_pack_initialize()) {
        write_log("HD texture dump and replacement pack requested");
    }
    snprintf(
        message,
        sizeof(message),
        "requested render resolution %dx%d, speed %d, target %d fps, race view %.2fx, fog scale %.3f",
        g_requested_width,
        g_requested_height,
        g_speed_percent,
        g_target_fps,
        g_race_draw_distance_multiplier,
        g_race_fog_distance_scale);
    write_log(message);
}

static enum pipeline_queue identify_pipeline_queue(void *queue)
{
    if (queue == g_game_module + 0x302540) {
        return PIPELINE_QUEUE_MASTER;
    }
    if (queue == g_game_module + 0x302B20) {
        return PIPELINE_QUEUE_RACE;
    }
    if (queue == g_game_module + 0x2FE620) {
        return PIPELINE_QUEUE_FRONTEND;
    }
    if (queue == g_game_module + 0x2FE3C0) {
        return PIPELINE_QUEUE_GRAPHICS;
    }
    return PIPELINE_QUEUE_COUNT;
}

static __attribute__((noinline)) int __cdecl traced_queue_send(
    void *queue,
    int *message,
    int flags)
{
    const enum pipeline_queue pipeline_queue = identify_pipeline_queue(queue);
    int *queued_message = message;
    int message_type;
    int result;

    if (pipeline_queue == PIPELINE_QUEUE_RACE && message && *message == 20 &&
        InterlockedCompareExchange(&g_high_frame_rate_enabled, 0, 0) &&
        (BYTE *)__builtin_return_address(0) == g_game_module + 0x71181) {
        if (InterlockedCompareExchange(&g_smooth_effects_enabled, 0, 0)) {
            queued_message = &g_race_sync_message;
        } else {
            const LONG phase =
                InterlockedCompareExchange(&g_race_sync_phase, 0, 0) ^ 1;
            InterlockedExchange(&g_race_sync_phase, phase);
            if (phase) {
                queued_message = &g_race_sync_message;
            }
        }
    }

    message_type = queued_message ? *queued_message : -1;
    result = g_original_queue_send(queue, queued_message, flags);

    if (g_pipeline_trace_enabled && result == 0 &&
        pipeline_queue < PIPELINE_QUEUE_COUNT &&
        message_type >= 0 && message_type < 32) {
        InterlockedIncrement(
            &g_pipeline_message_counts[pipeline_queue][message_type]);
    }
    return result;
}

static BOOL install_pipeline_trace_hook(void)
{
    static const BYTE expected_thunk[5] = {0xE9, 0x8B, 0x5B, 0x00, 0x00};
    BYTE *thunk;
    int32_t displacement;
    DWORD old_protection;
    DWORD ignored;

    if (!g_game_module) {
        return FALSE;
    }

    thunk = g_game_module + 0x1000;
    if (memcmp(thunk, expected_thunk, sizeof(expected_thunk)) != 0) {
        return FALSE;
    }

    g_original_queue_send = (queue_send_function)(g_game_module + 0x6B90);
    displacement = (int32_t)((BYTE *)traced_queue_send - (thunk + 5));
    if (!VirtualProtect(thunk, sizeof(expected_thunk), PAGE_EXECUTE_READWRITE, &old_protection)) {
        return FALSE;
    }

    memcpy(thunk + 1, &displacement, sizeof(displacement));
    FlushInstructionCache(GetCurrentProcess(), thunk, sizeof(expected_thunk));
    VirtualProtect(thunk, sizeof(expected_thunk), old_protection, &ignored);
    write_log("race synchronization queue hook installed; 60 Hz effect cadence active by default (F10 toggles)");
    return TRUE;
}

static int __cdecl should_process_race_worker_update(void)
{
    const LONG phase =
        (InterlockedIncrement(&g_race_worker_phase) - 1) % 6;

    if (phase != 5) {
        return 1;
    }

    // Message 22 marks a full update before both message types converge on
    // the common worker body. Do not let that flag leak into the next pulse
    // when this excess update is discarded.
    if (g_game_module) {
        InterlockedExchange(
            (volatile LONG *)(g_game_module + 0xA36F7C),
            0);
    }
    return 0;
}

static void write_relative_displacement(
    BYTE *instruction,
    BYTE *target,
    size_t instruction_size)
{
    const int32_t displacement =
        (int32_t)(target - (instruction + instruction_size));
    memcpy(instruction + instruction_size - sizeof(displacement),
        &displacement,
        sizeof(displacement));
}

static BOOL install_race_worker_pacer(void)
{
    static const BYTE expected_code[10] = {
        0xC7, 0x05, 0x60, 0x25, 0x70,
        0x00, 0x00, 0x00, 0x00, 0x00
    };
    BYTE *gate;
    BYTE *trampoline;
    BYTE *skip_label;
    DWORD old_protection;
    DWORD ignored;

    if (!g_game_module) {
        return FALSE;
    }

    gate = g_game_module + 0x6EF1C;
    if (memcmp(gate, expected_code, sizeof(expected_code)) != 0) {
        return FALSE;
    }

    trampoline = (BYTE *)VirtualAlloc(
        NULL,
        64,
        MEM_COMMIT | MEM_RESERVE,
        PAGE_EXECUTE_READWRITE);
    if (!trampoline) {
        return FALSE;
    }

    // call should_process_race_worker_update
    trampoline[0] = 0xE8;
    write_relative_displacement(
        trampoline,
        (BYTE *)should_process_race_worker_update,
        5);
    // test eax,eax; jz skip
    trampoline[5] = 0x85;
    trampoline[6] = 0xC0;
    trampoline[7] = 0x0F;
    trampoline[8] = 0x84;
    skip_label = trampoline + 28;
    write_relative_displacement(trampoline + 7, skip_label, 6);
    // Reproduce the displaced write, then continue the original worker body.
    memcpy(trampoline + 13, expected_code, sizeof(expected_code));
    trampoline[23] = 0xE9;
    write_relative_displacement(
        trampoline + 23,
        g_game_module + 0x6EF26,
        5);
    // Skipped updates still follow the retail acknowledgement/loop path.
    trampoline[28] = 0xE9;
    write_relative_displacement(
        trampoline + 28,
        g_game_module + 0x706AE,
        5);
    FlushInstructionCache(GetCurrentProcess(), trampoline, 33);

    if (!VirtualProtect(
        gate,
        sizeof(expected_code),
        PAGE_EXECUTE_READWRITE,
        &old_protection)) {
        VirtualFree(trampoline, 0, MEM_RELEASE);
        return FALSE;
    }
    gate[0] = 0xE9;
    write_relative_displacement(gate, trampoline, 5);
    memset(gate + 5, 0x90, sizeof(expected_code) - 5);
    FlushInstructionCache(GetCurrentProcess(), gate, sizeof(expected_code));
    VirtualProtect(gate, sizeof(expected_code), old_protection, &ignored);
    InterlockedExchange(&g_race_worker_phase, 0);
    write_log("verified 72-to-60 Hz race worker pacing trampoline installed");
    return TRUE;
}

static DWORD WINAPI write_pipeline_trace(LPVOID unused)
{
    LONG previous_heartbeat = 0;
    LONG previous_game_tick = 0;
    volatile LONG *heartbeat;
    volatile LONG *game_tick;

    (void)unused;
    if (!g_game_module) {
        return 1;
    }

    heartbeat = (volatile LONG *)(g_game_module + 0x2FDB7C);
    game_tick = (volatile LONG *)(g_game_module + 0x24FFEC);
    previous_heartbeat = *heartbeat;
    previous_game_tick = *game_tick;
    for (;;) {
        char message[448];
        LONG current_heartbeat;
        LONG heartbeat_delta;
        LONG current_game_tick;
        LONG game_tick_delta;
        LONG master_7;
        LONG master_9;
        LONG master_10;
        LONG master_12;
        LONG master_20;
        LONG master_22;
        LONG race_update;
        LONG race_sync;
        LONG race_draw;
        LONG frontend_update;
        LONG frontend_draw;

        Sleep(1000);
        current_heartbeat = *heartbeat;
        heartbeat_delta = current_heartbeat - previous_heartbeat;
        previous_heartbeat = current_heartbeat;
        current_game_tick = *game_tick;
        game_tick_delta = current_game_tick - previous_game_tick;
        previous_game_tick = current_game_tick;
        master_7 = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_MASTER][7], 0);
        master_9 = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_MASTER][9], 0);
        master_10 = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_MASTER][10], 0);
        master_12 = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_MASTER][12], 0);
        master_20 = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_MASTER][20], 0);
        master_22 = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_MASTER][22], 0);
        race_update = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_RACE][20], 0);
        race_sync = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_RACE][22], 0);
        race_draw = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_RACE][23], 0);
        frontend_update = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_FRONTEND][20], 0);
        frontend_draw = InterlockedExchange(
            &g_pipeline_message_counts[PIPELINE_QUEUE_FRONTEND][23], 0);
        snprintf(
            message,
            sizeof(message),
            "pipeline/s heartbeat=%ld gameTick=%ld master(7=%ld 9=%ld 10=%ld 12=%ld 20=%ld 22=%ld) race(update=%ld sync=%ld draw=%ld) frontend(update=%ld draw=%ld)",
            heartbeat_delta,
            game_tick_delta,
            master_7,
            master_9,
            master_10,
            master_12,
            master_20,
            master_22,
            race_update,
            race_sync,
            race_draw,
            frontend_update,
            frontend_draw);
        write_log(message);
    }
}

static BOOL write_frame_step_divisor(float divisor)
{
    DWORD old_protection;
    DWORD ignored;

    if (!g_frame_step_divisor ||
        !VirtualProtect(
            g_frame_step_divisor,
            sizeof(*g_frame_step_divisor),
            PAGE_READWRITE,
            &old_protection)) {
        return FALSE;
    }

    *g_frame_step_divisor = divisor;
    FlushInstructionCache(
        GetCurrentProcess(),
        g_frame_step_divisor,
        sizeof(*g_frame_step_divisor));
    VirtualProtect(
        g_frame_step_divisor,
        sizeof(*g_frame_step_divisor),
        old_protection,
        &ignored);
    return TRUE;
}

static BOOL set_high_frame_rate(BOOL enabled)
{
    char message[224];
    const float divisor = enabled
        ? g_target_frame_step_divisor
        : g_original_frame_step_divisor;

    InterlockedExchange(&g_high_rate_pulse_phase, 0);
    InterlockedExchange(&g_race_sync_phase, 0);
    if (!write_frame_step_divisor(divisor)) {
        write_log("frame-rate scheduler divisor could not be written");
        return FALSE;
    }

    InterlockedExchange(&g_high_frame_rate_enabled, enabled ? 1 : 0);
    snprintf(
        message,
        sizeof(message),
        "%s scheduler: divisor %.6f at speed %d (%.3f presentation pulses/sec)",
        enabled ? "high-frame-rate" : "original-frame-rate",
        divisor,
        g_speed_percent,
        ((float)g_speed_percent * 10.0f) / divisor);
    write_log(message);
    return TRUE;
}

static int __cdecl should_skip_simulation_update(void)
{
    volatile LONG *transition_guard;

    if (!g_game_module) {
        return 0;
    }

    transition_guard = (volatile LONG *)(g_game_module + 0x2F2D04);
    if (InterlockedCompareExchange(&g_high_frame_rate_enabled, 0, 0)) {
        const LONG pulses_per_simulation = (LONG)g_target_fps / 30;
        const LONG phase =
            (InterlockedIncrement(&g_high_rate_pulse_phase) - 1) %
            pulses_per_simulation;
        if (phase != 0) {
            volatile LONG *heartbeat =
                (volatile LONG *)(g_game_module + 0x2FDB7C);
            InterlockedDecrement(heartbeat);
            return 1;
        }
    }

    return *transition_guard != 0;
}

static BOOL install_simulation_rate_gate(void)
{
    static const BYTE expected_code[13] = {
        0x83, 0x3D, 0x04, 0x2D, 0x6F, 0x00, 0x00,
        0x0F, 0x85, 0xBB, 0x01, 0x00, 0x00
    };
    BYTE replacement[13] = {
        0xE8, 0, 0, 0, 0,
        0x85, 0xC0,
        0x0F, 0x85, 0, 0, 0, 0
    };
    BYTE *gate;
    BYTE *skip_target;
    int32_t call_displacement;
    int32_t skip_displacement;
    DWORD old_protection;
    DWORD ignored;

    if (!g_game_module) {
        return FALSE;
    }

    gate = g_game_module + 0x70FFE;
    skip_target = g_game_module + 0x711C6;
    if (memcmp(gate, expected_code, sizeof(expected_code)) != 0) {
        return FALSE;
    }

    call_displacement =
        (int32_t)((BYTE *)should_skip_simulation_update - (gate + 5));
    skip_displacement = (int32_t)(skip_target - (gate + sizeof(replacement)));
    memcpy(replacement + 1, &call_displacement, sizeof(call_displacement));
    memcpy(replacement + 9, &skip_displacement, sizeof(skip_displacement));
    if (!VirtualProtect(gate, sizeof(replacement), PAGE_EXECUTE_READWRITE, &old_protection)) {
        return FALSE;
    }

    memcpy(gate, replacement, sizeof(replacement));
    FlushInstructionCache(GetCurrentProcess(), gate, sizeof(replacement));
    VirtualProtect(gate, sizeof(replacement), old_protection, &ignored);
    write_log("verified high-rate presentation / 30 Hz simulation split gate installed");
    return TRUE;
}

static BOOL install_frame_rate_patch(void)
{
    static const BYTE expected_code[] = {
        0xDF, 0xAD, 0xC8, 0xFE, 0xFF, 0xFF,
        0xD8, 0x35, 0x00, 0x60, 0x57, 0x00,
        0xD8, 0x05, 0xD4, 0x95, 0x57, 0x00
    };
    BYTE *module = (BYTE *)GetModuleHandleW(NULL);
    BYTE *frame_step_code;

    if (!module) {
        return FALSE;
    }

    frame_step_code = module + 0x143A5E;
    if (memcmp(frame_step_code, expected_code, sizeof(expected_code)) != 0) {
        return FALSE;
    }

    g_frame_step_divisor = (float *)(module + 0x176000);
    if (*g_frame_step_divisor != 30.0f) {
        g_frame_step_divisor = NULL;
        return FALSE;
    }

    g_original_frame_step_divisor = *g_frame_step_divisor;
    g_target_frame_step_divisor =
        ((float)g_speed_percent * 10.0f) / (float)g_target_fps;
    if (!set_high_frame_rate(FALSE)) {
        g_frame_step_divisor = NULL;
        return FALSE;
    }

    write_log("verified frame-rate scheduler patch installed; F11 toggles high presentation");
    return TRUE;
}

static float requested_aspect_ratio(void)
{
    if (g_requested_width < 320 || g_requested_height < 200) {
        return 4.0f / 3.0f;
    }
    return (float)g_requested_width / (float)g_requested_height;
}

static int __cdecl widescreen_projection(
    int output_matrix,
    int normalization,
    float field_of_view,
    float aspect,
    float near_plane,
    float far_plane,
    float scale)
{
    const float output_aspect = requested_aspect_ratio();
    float corrected_aspect = aspect;
    float corrected_scale = scale;

    // XG2 hardcodes 4:3 in its single-player perspective cameras. Preserve
    // vertical FOV and widen only those matrices for a horizontal-plus view.
    if (output_aspect > 1.40f && aspect > 1.30f && aspect < 1.35f) {
        corrected_aspect = output_aspect;
        if (InterlockedCompareExchange(&g_projection_log_written, 1, 0) == 0) {
            char message[192];
            snprintf(
                message,
                sizeof(message),
                "projection aspect corrected from %.6f to %.6f",
                aspect,
                corrected_aspect);
            write_log(message);
        }
    }

    // The retail race call uses 0.2 here. Community offset notes identify
    // this exact argument as the fog-distance control; lower values push the
    // fog farther out. Restrict the change to race-like camera projections.
    if (far_plane >= 4000.0f && near_plane >= 39.0f && near_plane <= 101.0f &&
        scale > g_race_fog_distance_scale) {
        corrected_scale = g_race_fog_distance_scale;
    }

    return g_original_projection(
        output_matrix,
        normalization,
        field_of_view,
        corrected_aspect,
        near_plane,
        far_plane,
        corrected_scale);
}

static int __cdecl extended_race_camera(
    int camera_index,
    int distance_scale,
    int viewport,
    float field_of_view)
{
    enum {
        CAMERA_STATE_OFFSET = 0x1E5F48,
        CAMERA_STATE_STRIDE = 552,
        CAMERA_DRAW_DISTANCE_INDEX = 44,
        CAMERA_STATE_COUNT = 5
    };
    float original_multiplier;
    float extended_multiplier;
    int extended_distance_scale = distance_scale;

    memcpy(&original_multiplier, &distance_scale, sizeof(original_multiplier));
    extended_multiplier = original_multiplier;
    if (original_multiplier >= 0.25f && original_multiplier <= 8.0f &&
        original_multiplier < g_race_draw_distance_multiplier) {
        extended_multiplier = g_race_draw_distance_multiplier;
        memcpy(&extended_distance_scale, &extended_multiplier, sizeof(extended_distance_scale));
    }

    if (g_game_module && camera_index >= 0 && camera_index < CAMERA_STATE_COUNT &&
        InterlockedCompareExchange(&g_view_distance_log_written, 1, 0) == 0) {
        int *camera_state = (int *)(
            g_game_module + CAMERA_STATE_OFFSET + camera_index * CAMERA_STATE_STRIDE);
        const int base_draw_distance = camera_state[CAMERA_DRAW_DISTANCE_INDEX];
        char message[256];
        snprintf(
            message,
            sizeof(message),
            "race view active: camera %d, multiplier %.2f->%.2f, far %.0f->%.0f, fog scale 0.200->%.3f",
            camera_index,
            original_multiplier,
            extended_multiplier,
            (float)base_draw_distance * original_multiplier,
            (float)base_draw_distance * extended_multiplier,
            g_race_fog_distance_scale);
        write_log(message);
    }

    return g_original_race_camera(
        camera_index,
        extended_distance_scale,
        viewport,
        field_of_view);
}

static int safe_area_x(int x)
{
    const float output_aspect = requested_aspect_ratio();
    const float safe_scale = (4.0f / 3.0f) / output_aspect;
    const float safe_offset = 160.0f * (1.0f - safe_scale);
    const float corrected = (float)x * safe_scale + safe_offset;

    return corrected >= 0.0f ? (int)(corrected + 0.5f) : (int)(corrected - 0.5f);
}

static int __cdecl widescreen_texture_rectangle(
    int left,
    int top,
    int right,
    int bottom,
    float texture_left,
    float texture_top,
    float texture_right,
    float texture_bottom)
{
    const int horizontal_span = right >= left ? right - left : left - right;

    // Full-screen clears and fades must continue to cover the entire output.
    // Everything narrower is UI and belongs in the centered 4:3 safe area.
    if (requested_aspect_ratio() > 1.40f && horizontal_span < 318) {
        const int original_left = left;
        const int original_right = right;
        left = safe_area_x(left);
        right = safe_area_x(right);
        if (InterlockedCompareExchange(&g_rectangle_log_written, 1, 0) == 0) {
            char message[192];
            snprintf(
                message,
                sizeof(message),
                "texture rectangle safe area mapped x=%d..%d to %d..%d",
                original_left,
                original_right,
                left,
                right);
            write_log(message);
        }
    }

    return g_original_texture_rectangle(
        left,
        top,
        right,
        bottom,
        texture_left,
        texture_top,
        texture_right,
        texture_bottom);
}

static BOOL install_projection_hook(void)
{
    static const BYTE expected_thunk[5] = {0xE9, 0x2C, 0x38, 0x00, 0x00};
    BYTE *module = (BYTE *)GetModuleHandleW(NULL);
    BYTE *thunk;
    BYTE *expected_target;
    int32_t displacement;
    DWORD old_protection;
    DWORD ignored;

    if (!module) {
        write_log("projection hook could not find the game module");
        return FALSE;
    }

    thunk = module + 0x263F;
    expected_target = module + 0x5E70;
    if (memcmp(thunk, expected_thunk, sizeof(expected_thunk)) != 0) {
        return FALSE;
    }

    g_original_projection = (projection_function)expected_target;
    displacement = (int32_t)((BYTE *)widescreen_projection - (thunk + 5));
    if (!VirtualProtect(thunk, sizeof(expected_thunk), PAGE_EXECUTE_READWRITE, &old_protection)) {
        write_log("projection hook could not unlock the game thunk");
        return FALSE;
    }

    memcpy(thunk + 1, &displacement, sizeof(displacement));
    FlushInstructionCache(GetCurrentProcess(), thunk, sizeof(expected_thunk));
    VirtualProtect(thunk, sizeof(expected_thunk), old_protection, &ignored);
    write_log("horizontal-plus projection hook installed");
    return TRUE;
}

static BOOL install_race_camera_hook(void)
{
    static const BYTE expected_thunk[5] = {0xE9, 0x6F, 0x2C, 0x0C, 0x00};
    BYTE *thunk;
    int32_t displacement;
    DWORD old_protection;
    DWORD ignored;

    if (!g_game_module) {
        return FALSE;
    }

    thunk = g_game_module + 0x18D4;
    if (memcmp(thunk, expected_thunk, sizeof(expected_thunk)) != 0) {
        return FALSE;
    }

    g_original_race_camera = (race_camera_function)(g_game_module + 0xC4548);
    displacement = (int32_t)((BYTE *)extended_race_camera - (thunk + 5));
    if (!VirtualProtect(thunk, sizeof(expected_thunk), PAGE_EXECUTE_READWRITE, &old_protection)) {
        write_log("race camera hook could not unlock the game thunk");
        return FALSE;
    }

    memcpy(thunk + 1, &displacement, sizeof(displacement));
    FlushInstructionCache(GetCurrentProcess(), thunk, sizeof(expected_thunk));
    VirtualProtect(thunk, sizeof(expected_thunk), old_protection, &ignored);
    write_log("verified race draw-distance and fog hook installed");
    return TRUE;
}

static BOOL install_texture_rectangle_hook(void)
{
    static const BYTE expected_thunk[5] = {0xE9, 0xC7, 0x61, 0x00, 0x00};
    BYTE *module = (BYTE *)GetModuleHandleW(NULL);
    BYTE *thunk;
    int32_t displacement;
    DWORD old_protection;
    DWORD ignored;

    if (!module) {
        return FALSE;
    }

    thunk = module + 0x2644;
    if (memcmp(thunk, expected_thunk, sizeof(expected_thunk)) != 0) {
        return FALSE;
    }

    g_original_texture_rectangle = (texture_rectangle_function)(module + 0x8810);
    displacement = (int32_t)((BYTE *)widescreen_texture_rectangle - (thunk + 5));
    if (!VirtualProtect(thunk, sizeof(expected_thunk), PAGE_EXECUTE_READWRITE, &old_protection)) {
        write_log("texture rectangle hook could not unlock the game thunk");
        return FALSE;
    }

    memcpy(thunk + 1, &displacement, sizeof(displacement));
    FlushInstructionCache(GetCurrentProcess(), thunk, sizeof(expected_thunk));
    VirtualProtect(thunk, sizeof(expected_thunk), old_protection, &ignored);
    write_log("aspect-safe texture rectangle hook installed");
    return TRUE;
}

static BOOL CALLBACK find_game_window(HWND window, LPARAM context)
{
    DWORD process_id = 0;
    char class_name[64];
    GetWindowThreadProcessId(window, &process_id);
    if (process_id != GetCurrentProcessId()) {
        return TRUE;
    }

    if (!GetClassNameA(window, class_name, sizeof(class_name))) {
        return TRUE;
    }

    if (lstrcmpiA(class_name, "BoidsClass") == 0) {
        *(HWND *)context = window;
        return FALSE;
    }
    return TRUE;
}

static LRESULT CALLBACK movable_window_proc(HWND window, UINT message, WPARAM w_param, LPARAM l_param)
{
    switch (message) {
    case WM_KEYDOWN:
        if (w_param == VK_F10 && (l_param & 0x40000000) == 0) {
            const BOOL enabled =
                InterlockedCompareExchange(&g_smooth_effects_enabled, 0, 0) == 0;
            InterlockedExchange(&g_race_sync_phase, 0);
            InterlockedExchange(&g_smooth_effects_enabled, enabled ? 1 : 0);
            write_log(enabled
                ? "60 Hz effect cadence enabled"
                : "original 30 Hz effect cadence enabled");
            return 0;
        }
        if (w_param == VK_F11 && (l_param & 0x40000000) == 0) {
            const BOOL enabled =
                InterlockedCompareExchange(&g_high_frame_rate_enabled, 0, 0) == 0;
            set_high_frame_rate(enabled);
            return 0;
        }
        break;

    case WM_KEYUP:
        if (w_param == VK_F10 || w_param == VK_F11) {
            return 0;
        }
        break;

    case WM_NCHITTEST:
        // XG2 created a borderless fullscreen window and does not know how to
        // hit-test the caption that DxWrapper later adds.
        return DefWindowProcW(window, message, w_param, l_param);

    case WM_NCLBUTTONDOWN:
        if (w_param == HTCAPTION) {
            return DefWindowProcW(window, message, w_param, l_param);
        }
        break;

    case WM_NCLBUTTONDBLCLK:
        if (w_param == HTCAPTION) {
            return 0;
        }
        break;

    case WM_SYSCOMMAND:
        switch (w_param & 0xFFF0u) {
        case SC_MOVE:
            return DefWindowProcW(window, message, w_param, l_param);
        case SC_MAXIMIZE:
        case SC_SIZE:
            return 0;
        default:
            break;
        }
        break;

    case WM_ENTERSIZEMOVE:
        InterlockedExchange(&g_user_move, 1);
        write_log("caption move started");
        return DefWindowProcW(window, message, w_param, l_param);

    case WM_MOVING:
        if (InterlockedCompareExchange(&g_user_move, 1, 1)) {
            return TRUE;
        }
        break;

    case WM_WINDOWPOSCHANGING:
        if (InterlockedCompareExchange(&g_user_move, 1, 1) && l_param) {
            WINDOWPOS *position = (WINDOWPOS *)l_param;
            position->flags |= SWP_NOSIZE;
            return 0;
        }
        break;

    case WM_WINDOWPOSCHANGED:
        if (InterlockedCompareExchange(&g_user_move, 1, 1)) {
            return DefWindowProcW(window, message, w_param, l_param);
        }
        break;

    case WM_MOVE:
        if (InterlockedCompareExchange(&g_user_move, 1, 1)) {
            return 0;
        }
        break;

    case WM_EXITSIZEMOVE:
        if (InterlockedExchange(&g_user_move, 0)) {
            RECT rectangle;
            char message_buffer[128];
            GetWindowRect(window, &rectangle);
            snprintf(
                message_buffer,
                sizeof(message_buffer),
                "caption move finished at %ld,%ld",
                rectangle.left,
                rectangle.top);
            write_log(message_buffer);
            return DefWindowProcW(window, message, w_param, l_param);
        }
        break;

    default:
        break;
    }

    return CallWindowProcW(g_previous_window_proc, window, message, w_param, l_param);
}

static DWORD WINAPI install_window_hook(LPVOID unused)
{
    BOOL projection_hook_installed = FALSE;
    BOOL race_camera_hook_installed = FALSE;
    BOOL texture_rectangle_hook_installed = FALSE;
    BOOL frame_rate_patch_installed = FALSE;
    BOOL simulation_rate_gate_installed = FALSE;
    BOOL target_frame_rate_applied = FALSE;
    BOOL queue_send_hook_installed = FALSE;
    BOOL race_worker_pacer_installed = FALSE;
    BOOL pipeline_trace_thread_started = FALSE;
    BOOL d3d9_intercept_hook_installed = FALSE;

    (void)unused;
    g_game_module = (BYTE *)GetModuleHandleW(NULL);
    write_log("OpenXG2 window shim loaded");
    read_requested_resolution();

    for (unsigned int attempt = 0; attempt < 600; ++attempt) {
        if (!d3d9_intercept_hook_installed) {
            d3d9_intercept_hook_installed = install_d3d9_intercept_hook();
        }
        if (!projection_hook_installed) {
            projection_hook_installed = install_projection_hook();
        }
        if (!race_camera_hook_installed) {
            race_camera_hook_installed = install_race_camera_hook();
        }
        if (!texture_rectangle_hook_installed) {
            texture_rectangle_hook_installed = install_texture_rectangle_hook();
        }
        if (!simulation_rate_gate_installed) {
            simulation_rate_gate_installed = install_simulation_rate_gate();
        }
        if (!frame_rate_patch_installed) {
            frame_rate_patch_installed = install_frame_rate_patch();
        }
        if (simulation_rate_gate_installed && frame_rate_patch_installed &&
            !target_frame_rate_applied) {
            target_frame_rate_applied = set_high_frame_rate(g_target_fps > 30);
        }
        if (!queue_send_hook_installed) {
            queue_send_hook_installed = install_pipeline_trace_hook();
        }
        if (!race_worker_pacer_installed) {
            race_worker_pacer_installed = install_race_worker_pacer();
        }
        if (g_pipeline_trace_enabled && queue_send_hook_installed &&
            !pipeline_trace_thread_started) {
            HANDLE trace_thread = CreateThread(
                NULL,
                0,
                write_pipeline_trace,
                NULL,
                0,
                NULL);
            if (trace_thread) {
                CloseHandle(trace_thread);
                pipeline_trace_thread_started = TRUE;
            }
        }
        if (!g_game_window) {
            HWND candidate = NULL;
            EnumWindows(find_game_window, (LPARAM)&candidate);
            if (candidate && IsWindow(candidate)) {
                g_game_window = candidate;
            }
        }
        if (g_game_window && projection_hook_installed &&
            race_camera_hook_installed &&
            texture_rectangle_hook_installed && frame_rate_patch_installed &&
            simulation_rate_gate_installed && queue_send_hook_installed &&
            race_worker_pacer_installed && target_frame_rate_applied &&
            d3d9_intercept_hook_installed) {
            break;
        }
        Sleep(100);
    }

    if (!projection_hook_installed) {
        write_log("timed out waiting for verified projection code");
    }
    if (!race_camera_hook_installed) {
        write_log("timed out waiting for verified race camera code");
    }
    if (!texture_rectangle_hook_installed) {
        write_log("timed out waiting for verified texture rectangle code");
    }
    if (!frame_rate_patch_installed) {
        write_log("timed out waiting for verified frame-rate scheduler code");
    }
    if (!simulation_rate_gate_installed) {
        write_log("timed out waiting for verified simulation-rate gate code");
    }
    if (!queue_send_hook_installed) {
        write_log("timed out waiting for verified race synchronization queue code");
    }
    if (!race_worker_pacer_installed) {
        write_log("timed out waiting for verified race worker pacing code");
    }
    if (!d3d9_intercept_hook_installed) {
        write_log("timed out installing the D3D9 extension hook");
    }
    if (!g_game_window) {
        write_log("timed out waiting for BoidsClass window");
        return 1;
    }

    // Let DxWrapper finish installing its own window procedure first. Our
    // procedure must sit above it so all non-window-management messages still
    // follow the proven renderer path.
    Sleep(2000);
    SetLastError(ERROR_SUCCESS);
    g_previous_window_proc = (WNDPROC)SetWindowLongPtrW(
        g_game_window,
        GWLP_WNDPROC,
        (LONG_PTR)movable_window_proc);
    if (!g_previous_window_proc && GetLastError() != ERROR_SUCCESS) {
        write_log("failed to subclass BoidsClass window");
        return 2;
    }

    LONG style = GetWindowLongW(g_game_window, GWL_STYLE);
    style &= ~(WS_MAXIMIZEBOX | WS_THICKFRAME);
    SetWindowLongW(g_game_window, GWL_STYLE, style);
    SetWindowPos(
        g_game_window,
        NULL,
        0,
        0,
        0,
        0,
        SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
    write_log("BoidsClass window subclass installed");
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved)
{
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        HANDLE thread = CreateThread(NULL, 0, install_window_hook, NULL, 0, NULL);
        if (thread) {
            CloseHandle(thread);
        }
    }
    return TRUE;
}
