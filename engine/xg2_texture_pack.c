#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <objbase.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wincodec.h>

#include "xg2_texture_pack.h"
#include "MinHook.h"

#define XG2_MAX_TEXTURE_RECORDS 4096
#define XG2_MAX_TEXTURE_DIMENSION 2048
#define XG2_DRAW_TEXTURE_STAGES 2

typedef HRESULT (WINAPI *d3d9_create_texture_function)(
    IDirect3DDevice9 *device,
    UINT width,
    UINT height,
    UINT levels,
    DWORD usage,
    D3DFORMAT format,
    D3DPOOL pool,
    IDirect3DTexture9 **texture,
    HANDLE *shared_handle);
typedef HRESULT (WINAPI *d3d9_set_texture_function)(
    IDirect3DDevice9 *device,
    DWORD stage,
    IDirect3DBaseTexture9 *texture);
typedef HRESULT (WINAPI *d3d9_get_texture_function)(
    IDirect3DDevice9 *device,
    DWORD stage,
    IDirect3DBaseTexture9 **texture);
typedef HRESULT (WINAPI *d3d9_draw_primitive_function)(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT start_vertex,
    UINT primitive_count);
typedef HRESULT (WINAPI *d3d9_draw_indexed_primitive_function)(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    INT base_vertex_index,
    UINT minimum_vertex_index,
    UINT vertex_count,
    UINT start_index,
    UINT primitive_count);
typedef HRESULT (WINAPI *d3d9_draw_primitive_up_function)(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT primitive_count,
    const void *vertex_stream_zero_data,
    UINT vertex_stream_zero_stride);
typedef HRESULT (WINAPI *d3d9_draw_indexed_primitive_up_function)(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT minimum_vertex_index,
    UINT vertex_count,
    UINT primitive_count,
    const void *index_data,
    D3DFORMAT index_data_format,
    const void *vertex_stream_zero_data,
    UINT vertex_stream_zero_stride);
typedef HRESULT (WINAPI *d3d9_present_function)(
    IDirect3DDevice9 *device,
    const RECT *source_rectangle,
    const RECT *destination_rectangle,
    HWND destination_window_override,
    const RGNDATA *dirty_region);

struct texture_record {
    uint64_t hash;
    UINT width;
    UINT height;
    D3DFORMAT format;
    IDirect3DBaseTexture9 *replacement;
    volatile LONG replacement_bound;
};

struct draw_texture_state {
    DWORD stage;
    IDirect3DBaseTexture9 *original;
    BOOL replacement_bound;
};

static const GUID g_texture_record_guid = {
    0x62584732,
    0x5458,
    0x504b,
    {0x91, 0x42, 0x34, 0x2b, 0x8a, 0x73, 0x11, 0x09}
};

static volatile LONG g_initialized;
static BOOL g_enabled;
static CRITICAL_SECTION g_texture_lock;
static struct texture_record g_records[XG2_MAX_TEXTURE_RECORDS];
static UINT g_record_count;
static char g_root_path[MAX_PATH];
static char g_dump_path[MAX_PATH];
static char g_replacement_path[MAX_PATH];
static char g_log_path[MAX_PATH];
static char g_index_path[MAX_PATH];
static d3d9_create_texture_function g_original_create_texture;
static d3d9_set_texture_function g_original_set_texture;
static d3d9_get_texture_function g_original_get_texture;
static d3d9_draw_primitive_function g_original_draw_primitive;
static d3d9_draw_indexed_primitive_function g_original_draw_indexed_primitive;
static d3d9_draw_primitive_up_function g_original_draw_primitive_up;
static d3d9_draw_indexed_primitive_up_function g_original_draw_indexed_primitive_up;
static d3d9_present_function g_original_present;
static volatile LONG g_draw_capture_logged;
static volatile LONG g_function_hooks_installed;
static volatile LONG g_loaded_replacement_count;
static volatile LONG g_bound_replacement_count;
static volatile LONG g_failed_replacement_count;
static volatile LONG g_available_replacement_count;
static uint64_t g_loaded_replacement_hashes[XG2_MAX_TEXTURE_RECORDS];
static uint64_t g_bound_replacement_hashes[XG2_MAX_TEXTURE_RECORDS];
static UINT g_loaded_replacement_hash_count;
static UINT g_bound_replacement_hash_count;

static void texture_log(const char *message)
{
    HANDLE file;
    DWORD written;
    SYSTEMTIME time;
    char line[768];
    int length;

    if (!g_log_path[0]) {
        return;
    }
    file = CreateFileA(
        g_log_path,
        FILE_APPEND_DATA,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL,
        OPEN_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL);
    if (file == INVALID_HANDLE_VALUE) {
        return;
    }
    GetLocalTime(&time);
    length = snprintf(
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

static BOOL make_directory(const char *path)
{
    if (CreateDirectoryA(path, NULL)) {
        return TRUE;
    }
    return GetLastError() == ERROR_ALREADY_EXISTS;
}

static BOOL join_path(
    char *destination,
    size_t destination_size,
    const char *directory,
    const char *name)
{
    size_t directory_length;
    size_t name_length;
    BOOL needs_separator;

    if (!destination || destination_size == 0 || !directory || !name) {
        return FALSE;
    }
    directory_length = strlen(directory);
    name_length = strlen(name);
    needs_separator = directory_length > 0 &&
        directory[directory_length - 1] != '\\' &&
        directory[directory_length - 1] != '/';
    if (directory_length + (needs_separator ? 1u : 0u) + name_length + 1u >
        destination_size) {
        destination[0] = '\0';
        return FALSE;
    }

    memcpy(destination, directory, directory_length);
    if (needs_separator) {
        destination[directory_length++] = '\\';
    }
    memcpy(destination + directory_length, name, name_length + 1u);
    return TRUE;
}

static BOOL initialize_paths(void)
{
    char local_app_data[MAX_PATH];
    char openxg2_path[MAX_PATH];
    DWORD length;

    length = GetEnvironmentVariableA(
        "OPENXG2_TEXTURE_PACK_DIR",
        g_root_path,
        sizeof(g_root_path));
    if (length == 0 || length >= sizeof(g_root_path)) {
        length = GetEnvironmentVariableA(
            "LOCALAPPDATA",
            local_app_data,
            sizeof(local_app_data));
        if (length == 0 || length >= sizeof(local_app_data)) {
            return FALSE;
        }
        if (!join_path(
            openxg2_path,
            sizeof(openxg2_path),
            local_app_data,
            "OpenXG2")) {
            return FALSE;
        }
        if (!make_directory(openxg2_path)) {
            return FALSE;
        }
        if (!join_path(
            g_root_path,
            sizeof(g_root_path),
            openxg2_path,
            "texture_pack")) {
            return FALSE;
        }
    }

    if (!join_path(g_dump_path, sizeof(g_dump_path), g_root_path, "dump") ||
        !join_path(
        g_replacement_path,
        sizeof(g_replacement_path),
        g_root_path,
        "replacements") ||
        !join_path(
            g_log_path,
            sizeof(g_log_path),
            g_root_path,
            "texture-pack.log") ||
        !join_path(
            g_index_path,
            sizeof(g_index_path),
            g_root_path,
            "index.csv")) {
        return FALSE;
    }

    return make_directory(g_root_path) &&
        make_directory(g_dump_path) &&
        make_directory(g_replacement_path);
}

static LONG count_replacement_pngs(void)
{
    WIN32_FIND_DATAA find_data;
    char pattern[MAX_PATH];
    HANDLE find_handle;
    LONG count = 0;

    if (!join_path(
            pattern,
            sizeof(pattern),
            g_replacement_path,
            "*.png")) {
        return 0;
    }
    find_handle = FindFirstFileA(pattern, &find_data);
    if (find_handle == INVALID_HANDLE_VALUE) {
        return 0;
    }
    do {
        if (!(find_data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
            ++count;
        }
    } while (FindNextFileA(find_handle, &find_data));
    FindClose(find_handle);
    return count;
}

static void ensure_index_header(void)
{
    HANDLE file;
    LARGE_INTEGER size;
    static const char header[] =
        "hash,width,height,format,dump_file,replacement_file,status\r\n";
    DWORD written;

    file = CreateFileA(
        g_index_path,
        FILE_APPEND_DATA | GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL,
        OPEN_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL);
    if (file == INVALID_HANDLE_VALUE) {
        return;
    }
    if (GetFileSizeEx(file, &size) && size.QuadPart == 0) {
        WriteFile(file, header, (DWORD)(sizeof(header) - 1), &written, NULL);
    }
    CloseHandle(file);
}

BOOL xg2_texture_pack_initialize(void)
{
    char environment_value[8];
    DWORD environment_length;

    if (InterlockedCompareExchange(&g_initialized, 1, 0) != 0) {
        return g_enabled;
    }

    environment_length = GetEnvironmentVariableA(
        "OPENXG2_TEXTURE_PACK",
        environment_value,
        sizeof(environment_value));
    if (environment_length > 0 && environment_length < sizeof(environment_value)) {
        g_enabled = environment_value[0] != '0';
    } else {
        g_enabled =
            GetFileAttributesA("openxg2-texture-pack.flag") != INVALID_FILE_ATTRIBUTES;
    }
    if (!g_enabled) {
        return FALSE;
    }
    if (!initialize_paths()) {
        g_enabled = FALSE;
        return FALSE;
    }
    InitializeCriticalSection(&g_texture_lock);
    InterlockedExchange(
        &g_available_replacement_count,
        count_replacement_pngs());
    ensure_index_header();
    texture_log("texture pack enabled; original textures remain the fallback");
    return TRUE;
}

BOOL xg2_texture_pack_is_enabled(void)
{
    return g_enabled;
}

static void mark_replacement_bound(struct texture_record *record)
{
    if (record &&
        InterlockedCompareExchange(&record->replacement_bound, 1, 0) == 0) {
        UINT index;
        BOOL already_counted = FALSE;

        EnterCriticalSection(&g_texture_lock);
        for (index = 0; index < g_bound_replacement_hash_count; ++index) {
            if (g_bound_replacement_hashes[index] == record->hash) {
                already_counted = TRUE;
                break;
            }
        }
        if (!already_counted &&
            g_bound_replacement_hash_count < XG2_MAX_TEXTURE_RECORDS) {
            g_bound_replacement_hashes[g_bound_replacement_hash_count++] =
                record->hash;
            InterlockedIncrement(&g_bound_replacement_count);
        }
        LeaveCriticalSection(&g_texture_lock);
    }
}

static IWICImagingFactory *create_wic_factory(BOOL *uninitialize_com)
{
    IWICImagingFactory *factory = NULL;
    HRESULT initialize_result;
    HRESULT result;

    *uninitialize_com = FALSE;
    initialize_result = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    if (SUCCEEDED(initialize_result)) {
        *uninitialize_com = TRUE;
    } else if (initialize_result != RPC_E_CHANGED_MODE) {
        return NULL;
    }
    result = CoCreateInstance(
        &CLSID_WICImagingFactory,
        NULL,
        CLSCTX_INPROC_SERVER,
        &IID_IWICImagingFactory,
        (void **)&factory);
    if (FAILED(result)) {
        if (*uninitialize_com) {
            CoUninitialize();
            *uninitialize_com = FALSE;
        }
        return NULL;
    }
    return factory;
}

static void release_wic_factory(
    IWICImagingFactory *factory,
    BOOL uninitialize_com)
{
    if (factory) {
        IWICImagingFactory_Release(factory);
    }
    if (uninitialize_com) {
        CoUninitialize();
    }
}

static BOOL ansi_to_wide(const char *source, WCHAR *destination, int capacity)
{
    return MultiByteToWideChar(
        CP_UTF8,
        0,
        source,
        -1,
        destination,
        capacity) > 0;
}

static BOOL write_png(
    const char *path,
    UINT width,
    UINT height,
    const BYTE *pixels)
{
    BOOL uninitialize_com = FALSE;
    IWICImagingFactory *factory = create_wic_factory(&uninitialize_com);
    IWICStream *stream = NULL;
    IWICBitmapEncoder *encoder = NULL;
    IWICBitmapFrameEncode *frame = NULL;
    WICPixelFormatGUID pixel_format = GUID_WICPixelFormat32bppBGRA;
    WCHAR wide_path[MAX_PATH];
    const UINT stride = width * 4;
    const UINT buffer_size = stride * height;
    HRESULT result;
    BOOL success = FALSE;

    if (!factory) {
        return FALSE;
    }
    if (!ansi_to_wide(path, wide_path, MAX_PATH)) {
        release_wic_factory(factory, uninitialize_com);
        return FALSE;
    }
    result = IWICImagingFactory_CreateStream(factory, &stream);
    if (SUCCEEDED(result)) {
        result = IWICStream_InitializeFromFilename(stream, wide_path, GENERIC_WRITE);
    }
    if (SUCCEEDED(result)) {
        result = IWICImagingFactory_CreateEncoder(
            factory,
            &GUID_ContainerFormatPng,
            NULL,
            &encoder);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapEncoder_Initialize(
            encoder,
            (IStream *)stream,
            WICBitmapEncoderNoCache);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapEncoder_CreateNewFrame(encoder, &frame, NULL);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapFrameEncode_Initialize(frame, NULL);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapFrameEncode_SetSize(frame, width, height);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapFrameEncode_SetPixelFormat(frame, &pixel_format);
    }
    if (SUCCEEDED(result) && IsEqualGUID(&pixel_format, &GUID_WICPixelFormat32bppBGRA)) {
        result = IWICBitmapFrameEncode_WritePixels(
            frame,
            height,
            stride,
            buffer_size,
            (BYTE *)pixels);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapFrameEncode_Commit(frame);
    }
    if (SUCCEEDED(result)) {
        result = IWICBitmapEncoder_Commit(encoder);
    }
    success = SUCCEEDED(result);

    if (frame) {
        IWICBitmapFrameEncode_Release(frame);
    }
    if (encoder) {
        IWICBitmapEncoder_Release(encoder);
    }
    if (stream) {
        IWICStream_Release(stream);
    }
    release_wic_factory(factory, uninitialize_com);
    return success;
}

static BOOL read_png(
    const char *path,
    UINT *width,
    UINT *height,
    BYTE **pixels)
{
    BOOL uninitialize_com = FALSE;
    IWICImagingFactory *factory = create_wic_factory(&uninitialize_com);
    IWICBitmapDecoder *decoder = NULL;
    IWICBitmapFrameDecode *frame = NULL;
    IWICFormatConverter *converter = NULL;
    WCHAR wide_path[MAX_PATH];
    UINT decoded_width = 0;
    UINT decoded_height = 0;
    UINT stride;
    UINT buffer_size;
    BYTE *decoded_pixels = NULL;
    HRESULT result;
    BOOL success = FALSE;

    *pixels = NULL;
    if (!factory) {
        return FALSE;
    }
    if (!ansi_to_wide(path, wide_path, MAX_PATH)) {
        release_wic_factory(factory, uninitialize_com);
        return FALSE;
    }
    result = IWICImagingFactory_CreateDecoderFromFilename(
        factory,
        wide_path,
        NULL,
        GENERIC_READ,
        WICDecodeMetadataCacheOnLoad,
        &decoder);
    if (SUCCEEDED(result)) {
        result = IWICBitmapDecoder_GetFrame(decoder, 0, &frame);
    }
    if (SUCCEEDED(result)) {
        result = IWICImagingFactory_CreateFormatConverter(factory, &converter);
    }
    if (SUCCEEDED(result)) {
        result = IWICFormatConverter_Initialize(
            converter,
            (IWICBitmapSource *)frame,
            &GUID_WICPixelFormat32bppBGRA,
            WICBitmapDitherTypeNone,
            NULL,
            0.0,
            WICBitmapPaletteTypeCustom);
    }
    if (SUCCEEDED(result)) {
        result = IWICFormatConverter_GetSize(
            converter,
            &decoded_width,
            &decoded_height);
    }
    if (SUCCEEDED(result) &&
        decoded_width > 0 && decoded_height > 0 &&
        decoded_width <= XG2_MAX_TEXTURE_DIMENSION &&
        decoded_height <= XG2_MAX_TEXTURE_DIMENSION) {
        stride = decoded_width * 4;
        buffer_size = stride * decoded_height;
        decoded_pixels = (BYTE *)malloc(buffer_size);
        if (!decoded_pixels) {
            result = E_OUTOFMEMORY;
        }
    } else if (SUCCEEDED(result)) {
        result = E_INVALIDARG;
    }
    if (SUCCEEDED(result)) {
        result = IWICFormatConverter_CopyPixels(
            converter,
            NULL,
            stride,
            buffer_size,
            decoded_pixels);
    }
    if (SUCCEEDED(result)) {
        *width = decoded_width;
        *height = decoded_height;
        *pixels = decoded_pixels;
        decoded_pixels = NULL;
        success = TRUE;
    }

    free(decoded_pixels);
    if (converter) {
        IWICFormatConverter_Release(converter);
    }
    if (frame) {
        IWICBitmapFrameDecode_Release(frame);
    }
    if (decoder) {
        IWICBitmapDecoder_Release(decoder);
    }
    release_wic_factory(factory, uninitialize_com);
    return success;
}

static BYTE expand_5(UINT value)
{
    return (BYTE)((value * 255u + 15u) / 31u);
}

static BYTE expand_6(UINT value)
{
    return (BYTE)((value * 255u + 31u) / 63u);
}

static BYTE expand_4(UINT value)
{
    return (BYTE)(value * 17u);
}

static BOOL convert_texture_to_bgra(
    D3DFORMAT format,
    UINT width,
    UINT height,
    const D3DLOCKED_RECT *locked,
    BYTE *destination)
{
    UINT x;
    UINT y;

    for (y = 0; y < height; ++y) {
        const BYTE *source_row = (const BYTE *)locked->pBits + y * locked->Pitch;
        BYTE *destination_row = destination + y * width * 4;

        switch (format) {
        case D3DFMT_A8R8G8B8:
            memcpy(destination_row, source_row, width * 4);
            break;
        case D3DFMT_X8R8G8B8:
            for (x = 0; x < width; ++x) {
                destination_row[x * 4 + 0] = source_row[x * 4 + 0];
                destination_row[x * 4 + 1] = source_row[x * 4 + 1];
                destination_row[x * 4 + 2] = source_row[x * 4 + 2];
                destination_row[x * 4 + 3] = 255;
            }
            break;
        case D3DFMT_R8G8B8:
            for (x = 0; x < width; ++x) {
                destination_row[x * 4 + 0] = source_row[x * 3 + 0];
                destination_row[x * 4 + 1] = source_row[x * 3 + 1];
                destination_row[x * 4 + 2] = source_row[x * 3 + 2];
                destination_row[x * 4 + 3] = 255;
            }
            break;
        case D3DFMT_R5G6B5:
        case D3DFMT_X1R5G5B5:
        case D3DFMT_A1R5G5B5:
        case D3DFMT_A4R4G4B4:
            for (x = 0; x < width; ++x) {
                const uint16_t value = ((const uint16_t *)source_row)[x];
                if (format == D3DFMT_R5G6B5) {
                    destination_row[x * 4 + 0] = expand_5(value & 0x1f);
                    destination_row[x * 4 + 1] = expand_6((value >> 5) & 0x3f);
                    destination_row[x * 4 + 2] = expand_5((value >> 11) & 0x1f);
                    destination_row[x * 4 + 3] = 255;
                } else if (format == D3DFMT_A4R4G4B4) {
                    destination_row[x * 4 + 0] = expand_4(value & 0x0f);
                    destination_row[x * 4 + 1] = expand_4((value >> 4) & 0x0f);
                    destination_row[x * 4 + 2] = expand_4((value >> 8) & 0x0f);
                    destination_row[x * 4 + 3] = expand_4((value >> 12) & 0x0f);
                } else {
                    destination_row[x * 4 + 0] = expand_5(value & 0x1f);
                    destination_row[x * 4 + 1] = expand_5((value >> 5) & 0x1f);
                    destination_row[x * 4 + 2] = expand_5((value >> 10) & 0x1f);
                    destination_row[x * 4 + 3] =
                        format == D3DFMT_A1R5G5B5
                            ? ((value & 0x8000) ? 255 : 0)
                            : 255;
                }
            }
            break;
        case D3DFMT_L8:
        case D3DFMT_A8:
            for (x = 0; x < width; ++x) {
                const BYTE value = source_row[x];
                destination_row[x * 4 + 0] = format == D3DFMT_L8 ? value : 255;
                destination_row[x * 4 + 1] = format == D3DFMT_L8 ? value : 255;
                destination_row[x * 4 + 2] = format == D3DFMT_L8 ? value : 255;
                destination_row[x * 4 + 3] = format == D3DFMT_A8 ? value : 255;
            }
            break;
        case D3DFMT_A8L8:
            for (x = 0; x < width; ++x) {
                const BYTE luminance = source_row[x * 2 + 0];
                destination_row[x * 4 + 0] = luminance;
                destination_row[x * 4 + 1] = luminance;
                destination_row[x * 4 + 2] = luminance;
                destination_row[x * 4 + 3] = source_row[x * 2 + 1];
            }
            break;
        default:
            return FALSE;
        }
    }
    return TRUE;
}

static uint64_t hash_bytes(uint64_t hash, const void *data, size_t size)
{
    const BYTE *bytes = (const BYTE *)data;
    size_t index;

    for (index = 0; index < size; ++index) {
        hash ^= bytes[index];
        hash *= UINT64_C(1099511628211);
    }
    return hash;
}

static uint64_t hash_texture(UINT width, UINT height, const BYTE *pixels)
{
    uint64_t hash = UINT64_C(14695981039346656037);
    hash = hash_bytes(hash, &width, sizeof(width));
    hash = hash_bytes(hash, &height, sizeof(height));
    return hash_bytes(hash, pixels, (size_t)width * height * 4);
}

static void append_index(
    const struct texture_record *record,
    const char *dump_file,
    const char *replacement_file,
    const char *status)
{
    HANDLE file;
    DWORD written;
    char line[1024];
    int length;

    file = CreateFileA(
        g_index_path,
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
        "%016llx,%u,%u,%u,%s,%s,%s\r\n",
        (unsigned long long)record->hash,
        record->width,
        record->height,
        (unsigned int)record->format,
        dump_file ? dump_file : "",
        replacement_file ? replacement_file : "",
        status);
    if (length > 0) {
        WriteFile(file, line, (DWORD)length, &written, NULL);
    }
    CloseHandle(file);
}

static IDirect3DBaseTexture9 *create_replacement_texture(
    IDirect3DDevice9 *device,
    const char *path,
    UINT *replacement_width,
    UINT *replacement_height)
{
    BYTE *pixels = NULL;
    UINT width = 0;
    UINT height = 0;
    IDirect3DTexture9 *texture = NULL;
    D3DLOCKED_RECT locked;
    HRESULT result;
    UINT y;

    if (!read_png(path, &width, &height, &pixels)) {
        return NULL;
    }
    result = g_original_create_texture(
        device,
        width,
        height,
        1,
        0,
        D3DFMT_A8R8G8B8,
        D3DPOOL_MANAGED,
        &texture,
        NULL);
    if (SUCCEEDED(result)) {
        result = IDirect3DTexture9_LockRect(texture, 0, &locked, NULL, 0);
    }
    if (SUCCEEDED(result)) {
        for (y = 0; y < height; ++y) {
            memcpy(
                (BYTE *)locked.pBits + y * locked.Pitch,
                pixels + y * width * 4,
                width * 4);
        }
        result = IDirect3DTexture9_UnlockRect(texture, 0);
    }
    free(pixels);
    if (FAILED(result)) {
        if (texture) {
            IDirect3DTexture9_Release(texture);
        }
        return NULL;
    }
    *replacement_width = width;
    *replacement_height = height;
    return (IDirect3DBaseTexture9 *)texture;
}

static struct texture_record *record_texture(
    IDirect3DDevice9 *device,
    IDirect3DBaseTexture9 *base_texture)
{
    DWORD marker = 0;
    DWORD marker_size = sizeof(marker);
    IDirect3DTexture9 *texture = NULL;
    D3DSURFACE_DESC description;
    D3DLOCKED_RECT locked;
    struct texture_record *record;
    BYTE *pixels = NULL;
    char file_name[128];
    char dump_file[MAX_PATH];
    char replacement_file[MAX_PATH];
    char replacement_name[128];
    char message[512];
    UINT replacement_width = 0;
    UINT replacement_height = 0;
    BOOL supported = FALSE;
    HRESULT result;

    result = IDirect3DBaseTexture9_GetPrivateData(
        base_texture,
        &g_texture_record_guid,
        &marker,
        &marker_size);
    if (SUCCEEDED(result) && marker > 0 && marker <= g_record_count) {
        return &g_records[marker - 1];
    }
    if (g_record_count >= XG2_MAX_TEXTURE_RECORDS) {
        return NULL;
    }

    record = &g_records[g_record_count];
    memset(record, 0, sizeof(*record));
    marker = ++g_record_count;
    IDirect3DBaseTexture9_SetPrivateData(
        base_texture,
        &g_texture_record_guid,
        &marker,
        sizeof(marker),
        0);

    result = IDirect3DBaseTexture9_QueryInterface(
        base_texture,
        &IID_IDirect3DTexture9,
        (void **)&texture);
    if (FAILED(result) || !texture) {
        append_index(record, NULL, NULL, "not_texture_2d");
        return record;
    }
    result = IDirect3DTexture9_GetLevelDesc(texture, 0, &description);
    if (FAILED(result)) {
        append_index(record, NULL, NULL, "description_failed");
        IDirect3DTexture9_Release(texture);
        return record;
    }
    record->width = description.Width;
    record->height = description.Height;
    record->format = description.Format;
    if (description.Width < 2 || description.Height < 2 ||
        description.Width > XG2_MAX_TEXTURE_DIMENSION ||
        description.Height > XG2_MAX_TEXTURE_DIMENSION ||
        (description.Usage & (D3DUSAGE_RENDERTARGET | D3DUSAGE_DEPTHSTENCIL))) {
        append_index(record, NULL, NULL, "filtered");
        IDirect3DTexture9_Release(texture);
        return record;
    }

    pixels = (BYTE *)malloc((size_t)description.Width * description.Height * 4);
    if (!pixels) {
        append_index(record, NULL, NULL, "allocation_failed");
        IDirect3DTexture9_Release(texture);
        return record;
    }
    result = IDirect3DTexture9_LockRect(texture, 0, &locked, NULL, D3DLOCK_READONLY);
    if (FAILED(result)) {
        result = IDirect3DTexture9_LockRect(texture, 0, &locked, NULL, 0);
    }
    if (SUCCEEDED(result)) {
        supported = convert_texture_to_bgra(
            description.Format,
            description.Width,
            description.Height,
            &locked,
            pixels);
        IDirect3DTexture9_UnlockRect(texture, 0);
    }
    if (!supported) {
        snprintf(
            message,
            sizeof(message),
            "skipped texture %ux%u format=%u; unsupported or not lockable",
            description.Width,
            description.Height,
            (unsigned int)description.Format);
        texture_log(message);
        append_index(record, NULL, NULL, "unsupported");
        free(pixels);
        IDirect3DTexture9_Release(texture);
        return record;
    }

    record->hash = hash_texture(description.Width, description.Height, pixels);
    snprintf(
        file_name,
        sizeof(file_name),
        "%016llx_%ux%u.png",
        (unsigned long long)record->hash,
        description.Width,
        description.Height);
    if (!join_path(dump_file, sizeof(dump_file), g_dump_path, file_name)) {
        append_index(record, file_name, NULL, "dump_path_too_long");
        free(pixels);
        IDirect3DTexture9_Release(texture);
        return record;
    }
    if (GetFileAttributesA(dump_file) == INVALID_FILE_ATTRIBUTES) {
        if (write_png(
            dump_file,
            description.Width,
            description.Height,
            pixels)) {
            snprintf(
                message,
                sizeof(message),
                "dumped %s format=%u",
                file_name,
                (unsigned int)description.Format);
            texture_log(message);
        } else {
            texture_log("failed to write a texture PNG");
        }
    }
    free(pixels);

    snprintf(
        replacement_name,
        sizeof(replacement_name),
        "%016llx.png",
        (unsigned long long)record->hash);
    if (!join_path(
        replacement_file,
        sizeof(replacement_file),
        g_replacement_path,
        replacement_name)) {
        append_index(record, file_name, NULL, "replacement_path_too_long");
        IDirect3DTexture9_Release(texture);
        return record;
    }
    if (GetFileAttributesA(replacement_file) == INVALID_FILE_ATTRIBUTES) {
        if (!join_path(
            replacement_file,
            sizeof(replacement_file),
            g_replacement_path,
            file_name)) {
            append_index(record, file_name, NULL, "replacement_path_too_long");
            IDirect3DTexture9_Release(texture);
            return record;
        }
    }
    if (GetFileAttributesA(replacement_file) != INVALID_FILE_ATTRIBUTES) {
        record->replacement = create_replacement_texture(
            device,
            replacement_file,
            &replacement_width,
            &replacement_height);
        if (record->replacement) {
            UINT hash_index;
            BOOL already_counted = FALSE;

            for (hash_index = 0;
                 hash_index < g_loaded_replacement_hash_count;
                 ++hash_index) {
                if (g_loaded_replacement_hashes[hash_index] == record->hash) {
                    already_counted = TRUE;
                    break;
                }
            }
            if (!already_counted &&
                g_loaded_replacement_hash_count < XG2_MAX_TEXTURE_RECORDS) {
                g_loaded_replacement_hashes[g_loaded_replacement_hash_count++] =
                    record->hash;
                InterlockedIncrement(&g_loaded_replacement_count);
            }
            IDirect3DBaseTexture9_SetPrivateData(
                record->replacement,
                &g_texture_record_guid,
                &marker,
                sizeof(marker),
                0);
            snprintf(
                message,
                sizeof(message),
                "loaded replacement %016llx original=%ux%u replacement=%ux%u",
                (unsigned long long)record->hash,
                record->width,
                record->height,
                replacement_width,
                replacement_height);
            texture_log(message);
            append_index(record, file_name, replacement_file, "replaced");
        } else {
            InterlockedIncrement(&g_failed_replacement_count);
            append_index(record, file_name, replacement_file, "replacement_failed");
        }
    } else {
        append_index(record, file_name, NULL, "dumped");
    }
    IDirect3DTexture9_Release(texture);
    return record;
}

static HRESULT WINAPI texture_pack_set_texture(
    IDirect3DDevice9 *device,
    DWORD stage,
    IDirect3DBaseTexture9 *texture)
{
    IDirect3DBaseTexture9 *bound_texture = texture;
    struct texture_record *record = NULL;
    HRESULT result;

    if (texture && stage < 8) {
        EnterCriticalSection(&g_texture_lock);
        record = record_texture(device, texture);
        if (record && record->replacement) {
            bound_texture = record->replacement;
        }
        LeaveCriticalSection(&g_texture_lock);
    }
    result = g_original_set_texture(device, stage, bound_texture);
    if (SUCCEEDED(result) && record && bound_texture == record->replacement) {
        mark_replacement_bound(record);
    }
    return result;
}

static UINT prepare_draw_textures(
    IDirect3DDevice9 *device,
    struct draw_texture_state states[XG2_DRAW_TEXTURE_STAGES])
{
    UINT state_count = 0;
    DWORD stage;

    if (InterlockedCompareExchange(&g_draw_capture_logged, 1, 0) == 0) {
        texture_log("D3D9 draw boundary reached; inspecting active texture stages");
    }
    for (stage = 0; stage < XG2_DRAW_TEXTURE_STAGES; ++stage) {
        IDirect3DBaseTexture9 *texture = NULL;
        struct texture_record *record;
        BOOL replacement_bound = FALSE;

        if (FAILED(g_original_get_texture(device, stage, &texture)) || !texture) {
            continue;
        }
        states[state_count].stage = stage;
        states[state_count].original = texture;
        states[state_count].replacement_bound = FALSE;

        EnterCriticalSection(&g_texture_lock);
        record = record_texture(device, texture);
        if (record && record->replacement && record->replacement != texture &&
            SUCCEEDED(g_original_set_texture(device, stage, record->replacement))) {
            states[state_count].replacement_bound = TRUE;
            replacement_bound = TRUE;
        }
        LeaveCriticalSection(&g_texture_lock);
        if (replacement_bound) {
            mark_replacement_bound(record);
        }
        ++state_count;
    }
    return state_count;
}

static void restore_draw_textures(
    IDirect3DDevice9 *device,
    struct draw_texture_state states[XG2_DRAW_TEXTURE_STAGES],
    UINT state_count)
{
    while (state_count > 0) {
        struct draw_texture_state *state = &states[--state_count];
        if (state->replacement_bound) {
            g_original_set_texture(device, state->stage, state->original);
        }
        IDirect3DBaseTexture9_Release(state->original);
    }
}

static HRESULT WINAPI texture_pack_draw_primitive(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT start_vertex,
    UINT primitive_count)
{
    struct draw_texture_state states[XG2_DRAW_TEXTURE_STAGES];
    UINT state_count = prepare_draw_textures(device, states);
    HRESULT result = g_original_draw_primitive(
        device,
        primitive_type,
        start_vertex,
        primitive_count);
    restore_draw_textures(device, states, state_count);
    return result;
}

static HRESULT WINAPI texture_pack_draw_indexed_primitive(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    INT base_vertex_index,
    UINT minimum_vertex_index,
    UINT vertex_count,
    UINT start_index,
    UINT primitive_count)
{
    struct draw_texture_state states[XG2_DRAW_TEXTURE_STAGES];
    UINT state_count = prepare_draw_textures(device, states);
    HRESULT result = g_original_draw_indexed_primitive(
        device,
        primitive_type,
        base_vertex_index,
        minimum_vertex_index,
        vertex_count,
        start_index,
        primitive_count);
    restore_draw_textures(device, states, state_count);
    return result;
}

static HRESULT WINAPI texture_pack_draw_primitive_up(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT primitive_count,
    const void *vertex_stream_zero_data,
    UINT vertex_stream_zero_stride)
{
    struct draw_texture_state states[XG2_DRAW_TEXTURE_STAGES];
    UINT state_count = prepare_draw_textures(device, states);
    HRESULT result = g_original_draw_primitive_up(
        device,
        primitive_type,
        primitive_count,
        vertex_stream_zero_data,
        vertex_stream_zero_stride);
    restore_draw_textures(device, states, state_count);
    return result;
}

static HRESULT WINAPI texture_pack_draw_indexed_primitive_up(
    IDirect3DDevice9 *device,
    D3DPRIMITIVETYPE primitive_type,
    UINT minimum_vertex_index,
    UINT vertex_count,
    UINT primitive_count,
    const void *index_data,
    D3DFORMAT index_data_format,
    const void *vertex_stream_zero_data,
    UINT vertex_stream_zero_stride)
{
    struct draw_texture_state states[XG2_DRAW_TEXTURE_STAGES];
    UINT state_count = prepare_draw_textures(device, states);
    HRESULT result = g_original_draw_indexed_primitive_up(
        device,
        primitive_type,
        minimum_vertex_index,
        vertex_count,
        primitive_count,
        index_data,
        index_data_format,
        vertex_stream_zero_data,
        vertex_stream_zero_stride);
    restore_draw_textures(device, states, state_count);
    return result;
}

struct status_glyph {
    char character;
    BYTE rows[7];
};

static const struct status_glyph g_status_glyphs[] = {
    {'0', {14, 17, 19, 21, 25, 17, 14}},
    {'1', {4, 12, 4, 4, 4, 4, 14}},
    {'2', {14, 17, 1, 2, 4, 8, 31}},
    {'3', {30, 1, 1, 14, 1, 1, 30}},
    {'4', {2, 6, 10, 18, 31, 2, 2}},
    {'5', {31, 16, 16, 30, 1, 1, 30}},
    {'6', {14, 16, 16, 30, 17, 17, 14}},
    {'7', {31, 1, 2, 4, 8, 8, 8}},
    {'8', {14, 17, 17, 14, 17, 17, 14}},
    {'9', {14, 17, 17, 15, 1, 1, 14}},
    {'A', {14, 17, 17, 31, 17, 17, 17}},
    {'C', {14, 17, 16, 16, 16, 17, 14}},
    {'D', {30, 17, 17, 17, 17, 17, 30}},
    {'E', {31, 16, 16, 30, 16, 16, 31}},
    {'H', {17, 17, 17, 31, 17, 17, 17}},
    {'I', {31, 4, 4, 4, 4, 4, 31}},
    {'L', {16, 16, 16, 16, 16, 16, 31}},
    {'O', {14, 17, 17, 17, 17, 17, 14}},
    {'R', {30, 17, 17, 30, 20, 18, 17}},
    {'T', {31, 4, 4, 4, 4, 4, 4}},
    {'V', {17, 17, 17, 17, 17, 10, 4}},
    {'W', {17, 17, 17, 21, 21, 21, 10}},
    {'X', {17, 17, 10, 4, 10, 17, 17}},
    {':', {0, 4, 4, 0, 4, 4, 0}},
    {'/', {1, 2, 2, 4, 8, 8, 16}}
};

#define XG2_STATUS_MAX_RECTS 512

static const BYTE *find_status_glyph(char character)
{
    UINT index;

    for (index = 0;
         index < sizeof(g_status_glyphs) / sizeof(g_status_glyphs[0]);
         ++index) {
        if (g_status_glyphs[index].character == character) {
            return g_status_glyphs[index].rows;
        }
    }
    return NULL;
}

static void append_status_text(
    D3DRECT rectangles[XG2_STATUS_MAX_RECTS],
    DWORD *rectangle_count,
    const char *text,
    int start_x,
    int start_y,
    int scale)
{
    int character_index;

    for (character_index = 0; text[character_index]; ++character_index) {
        const BYTE *rows = find_status_glyph(text[character_index]);
        int row;

        if (!rows) {
            continue;
        }
        for (row = 0; row < 7; ++row) {
            int column;

            for (column = 0; column < 5; ++column) {
                int left;
                int top;

                if (!(rows[row] & (1u << (4 - column)))) {
                    continue;
                }
                left = start_x + (character_index * 6 + column) * scale;
                top = start_y + row * scale;
                if (*rectangle_count >= XG2_STATUS_MAX_RECTS) {
                    return;
                }
                rectangles[*rectangle_count].x1 = left;
                rectangles[*rectangle_count].y1 = top;
                rectangles[*rectangle_count].x2 = left + scale;
                rectangles[*rectangle_count].y2 = top + scale;
                ++*rectangle_count;
            }
        }
    }
}

static void draw_texture_pack_status(IDirect3DDevice9 *device)
{
    D3DRECT shadow_rectangles[XG2_STATUS_MAX_RECTS];
    D3DRECT status_rectangles[XG2_STATUS_MAX_RECTS];
    IDirect3DSurface9 *original_render_target = NULL;
    IDirect3DSurface9 *original_depth_stencil = NULL;
    IDirect3DSurface9 *back_buffer = NULL;
    D3DSURFACE_DESC back_buffer_description;
    char status[64];
    DWORD status_color;
    LONG loaded_count;
    LONG bound_count;
    LONG failed_count;
    LONG available_count;
    DWORD shadow_count = 0;
    DWORD status_count = 0;
    int scale;
    int x;
    int y;

    if (FAILED(IDirect3DDevice9_GetRenderTarget(
            device,
            0,
            &original_render_target)) ||
        !original_render_target) {
        return;
    }
    IDirect3DDevice9_GetDepthStencilSurface(device, &original_depth_stencil);
    if (FAILED(IDirect3DDevice9_GetBackBuffer(
            device,
            0,
            0,
            D3DBACKBUFFER_TYPE_MONO,
            &back_buffer)) ||
        !back_buffer ||
        FAILED(IDirect3DSurface9_GetDesc(
            back_buffer,
            &back_buffer_description))) {
        if (back_buffer) {
            IDirect3DSurface9_Release(back_buffer);
        }
        if (original_depth_stencil) {
            IDirect3DSurface9_Release(original_depth_stencil);
        }
        IDirect3DSurface9_Release(original_render_target);
        return;
    }
    bound_count = InterlockedCompareExchange(
        &g_bound_replacement_count,
        0,
        0);
    loaded_count = InterlockedCompareExchange(
        &g_loaded_replacement_count,
        0,
        0);
    failed_count = InterlockedCompareExchange(
        &g_failed_replacement_count,
        0,
        0);
    available_count = InterlockedCompareExchange(
        &g_available_replacement_count,
        0,
        0);
    if (bound_count > 0) {
        snprintf(
            status,
            sizeof(status),
            "HD TEX: %ld/%ld ACTIVE",
            bound_count,
            available_count);
        status_color = D3DCOLOR_XRGB(80, 255, 120);
    } else if (loaded_count > 0) {
        snprintf(
            status,
            sizeof(status),
            "HD TEX: %ld/%ld LOADED",
            loaded_count,
            available_count);
        status_color = D3DCOLOR_XRGB(80, 220, 255);
    } else if (failed_count > 0) {
        snprintf(
            status,
            sizeof(status),
            "HD TEX: 0/%ld ERROR",
            available_count);
        status_color = D3DCOLOR_XRGB(255, 90, 90);
    } else {
        snprintf(
            status,
            sizeof(status),
            "HD TEX: 0/%ld WAIT",
            available_count);
        status_color = D3DCOLOR_XRGB(255, 205, 64);
    }

    scale = (int)(back_buffer_description.Height / 360);
    if (scale < 2) {
        scale = 2;
    } else if (scale > 6) {
        scale = 6;
    }
    x = (int)(back_buffer_description.Height * 3 / 20);
    y = (int)(back_buffer_description.Height / 60);
    append_status_text(
        shadow_rectangles,
        &shadow_count,
        status,
        x + 1,
        y + 1,
        scale);
    append_status_text(
        status_rectangles,
        &status_count,
        status,
        x,
        y,
        scale);
    if (status_count == 0) {
        goto restore_surfaces;
    }
    IDirect3DDevice9_SetDepthStencilSurface(device, NULL);
    if (FAILED(IDirect3DDevice9_SetRenderTarget(device, 0, back_buffer))) {
        goto restore_surfaces;
    }
    IDirect3DDevice9_Clear(
        device,
        shadow_count,
        shadow_rectangles,
        D3DCLEAR_TARGET,
        D3DCOLOR_XRGB(0, 0, 0),
        1.0f,
        0);
    IDirect3DDevice9_Clear(
        device,
        status_count,
        status_rectangles,
        D3DCLEAR_TARGET,
        status_color,
        1.0f,
        0);

restore_surfaces:
    IDirect3DDevice9_SetRenderTarget(device, 0, original_render_target);
    IDirect3DDevice9_SetDepthStencilSurface(device, original_depth_stencil);
    IDirect3DSurface9_Release(back_buffer);
    if (original_depth_stencil) {
        IDirect3DSurface9_Release(original_depth_stencil);
    }
    IDirect3DSurface9_Release(original_render_target);
}

static HRESULT WINAPI texture_pack_present(
    IDirect3DDevice9 *device,
    const RECT *source_rectangle,
    const RECT *destination_rectangle,
    HWND destination_window_override,
    const RGNDATA *dirty_region)
{
    draw_texture_pack_status(device);
    return g_original_present(
        device,
        source_rectangle,
        destination_rectangle,
        destination_window_override,
        dirty_region);
}

static BOOL create_texture_hook(
    void *target,
    void *replacement,
    void *original_function)
{
    MH_STATUS status = MH_CreateHook(target, replacement, original_function);
    return status == MH_OK || status == MH_ERROR_ALREADY_CREATED;
}

static BOOL install_texture_function_hooks(void **vtable)
{
    MH_STATUS status;

    if (InterlockedCompareExchange(&g_function_hooks_installed, 1, 0) != 0) {
        return TRUE;
    }
    status = MH_Initialize();
    if (status != MH_OK && status != MH_ERROR_ALREADY_INITIALIZED) {
        InterlockedExchange(&g_function_hooks_installed, 0);
        return FALSE;
    }

    if (!create_texture_hook(
            vtable[17],
            (void *)texture_pack_present,
            &g_original_present) ||
        !create_texture_hook(
            vtable[65],
            (void *)texture_pack_set_texture,
            &g_original_set_texture) ||
        !create_texture_hook(
            vtable[81],
            (void *)texture_pack_draw_primitive,
            &g_original_draw_primitive) ||
        !create_texture_hook(
            vtable[82],
            (void *)texture_pack_draw_indexed_primitive,
            &g_original_draw_indexed_primitive) ||
        !create_texture_hook(
            vtable[83],
            (void *)texture_pack_draw_primitive_up,
            &g_original_draw_primitive_up) ||
        !create_texture_hook(
            vtable[84],
            (void *)texture_pack_draw_indexed_primitive_up,
            &g_original_draw_indexed_primitive_up)) {
        MH_Uninitialize();
        InterlockedExchange(&g_function_hooks_installed, 0);
        return FALSE;
    }

    status = MH_EnableHook(MH_ALL_HOOKS);
    if (status != MH_OK) {
        MH_Uninitialize();
        InterlockedExchange(&g_function_hooks_installed, 0);
        return FALSE;
    }
    texture_log("D3D9 texture-pack MinHook function hooks installed");
    return TRUE;
}

BOOL xg2_texture_pack_hook_device(IDirect3DDevice9 *device)
{
    void **vtable;

    if (!g_enabled || !device) {
        return !g_enabled;
    }
    vtable = *(void ***)device;
    if (!vtable) {
        return FALSE;
    }
    memcpy(&g_original_create_texture, &vtable[23], sizeof(g_original_create_texture));
    memcpy(&g_original_get_texture, &vtable[64], sizeof(g_original_get_texture));
    return install_texture_function_hooks(vtable);
}
