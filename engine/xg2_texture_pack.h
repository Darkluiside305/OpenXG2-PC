#pragma once

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>

BOOL xg2_texture_pack_initialize(void);
BOOL xg2_texture_pack_is_enabled(void);
BOOL xg2_texture_pack_hook_device(IDirect3DDevice9 *device);
