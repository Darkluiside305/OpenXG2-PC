# Third-Party Notices

OpenXG2 distributes or builds against the following third-party projects. They
are not covered by the OpenXG2 MIT license and retain their original licenses.

## DxWrapper

- Project: <https://github.com/elishacloud/dxwrapper>
- Version used: `v1.7.8400.25`
- Copyright: Elisha Riedlinger and contributors
- License: zlib-style license, with additional notices for bundled components

The Windows launcher installer contains the upstream `ddraw.dll` stub and
`dxwrapper.dll`. The complete upstream license and third-party notices are
preserved in
`third_party/dxwrapper-v1.7.8400.25/UPSTREAM_README.md`. OpenXG2 does not claim
authorship of DxWrapper.

## MinHook

- Project: <https://github.com/TsudaKageyu/minhook>
- Version used: `v1.3.4`
- Copyright: 2009-2017 Tsuda Kageyu
- License: 2-clause BSD

The source and license are preserved under `third_party/minhook-v1.3.4`.

## Real-ESRGAN NCNN Vulkan

- Project: <https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan>
- Runtime package: `realesrgan-ncnn-vulkan-20220424-windows`
- License: BSD 3-Clause

The Texture Upscale Studio and Remote Upscale Server installers contain the
upstream command-line runtime and models. They are not stored as source files
in this repository. Source is available from the upstream project.

## Python packages

The texture tools can use Pillow, NumPy, PyTorch, torchvision, PyInstaller, and
their transitive dependencies. Those packages are installed separately or
collected into the texture-tool installers under their respective licenses.

## Inno Setup

The Windows setup executables are produced with Inno Setup 6. Inno Setup is a
build tool and is not part of the OpenXG2 source tree.

