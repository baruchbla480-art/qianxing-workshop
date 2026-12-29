# Tumblify

Physics-based object placement for Blender. Drop, stack, fill and emit your meshes with real-time physics, then keep the result as light instances or bake the fall to keyframes. Powered by [Box3D](https://github.com/erincatto/box3d).

This repository is the complete source for the Tumblify add-on as sold on Superhive: the Blender add-on (Python) and the native bridge that wraps Box3D. Ready-to-install builds, documentation and support are on the Superhive product page.

- Version: 1.0
- Blender 5.2 and 5.3, Windows x64

## License

- Tumblify's Python code and native bridge: **GPL-3.0-only**, see [LICENSE](LICENSE).
- Box3D (in `vendor/box3d`): **MIT**, see `vendor/box3d/LICENSE`. The notice shipped with the add-on is in `src/Tumblify/LICENSE_BOX3D.txt`.

The bundled Box3D is based on commit `f36d061ba26998c87cb7dc593a4065aaa03fb7eb` with Tumblify's local Mesh/Height Field contact-query changes. Build from this copy rather than the unmodified upstream revision.

## Layout

| Path | Contents |
| --- | --- |
| `src/Tumblify` | The Blender extension (Python, `blender_manifest.toml`) |
| `native` | C/C++ bridge between Blender and Box3D, CMake project |
| `vendor/box3d` | Box3D source with Tumblify's changes |
| `Build-Native.ps1` | Builds `native/bin/box3d_blender.dll` |

## Building

Windows x64, CMake 3.22+ and Visual Studio 2022 C++ Build Tools with the Windows SDK. Build from a folder on a local NTFS disk (the linker cannot memory-map its output on some virtual or cloud-synced drives). From the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File .\Build-Native.ps1
```

The DLL lands in `native/bin/box3d_blender.dll`. The build script does not touch an installed add-on.

The build is deterministic (`/experimental:deterministic`, `/Brepro`, source paths mapped with `/pathmap`): the same sources built with the same MSVC version give byte-identical DLLs in any folder. A different MSVC version gives a different, equally valid binary.

## Release binary and provenance

The DLL shipped in Tumblify releases is built by the [Native build](.github/workflows/native.yml) workflow on a GitHub-hosted `windows-2022` runner, from the tagged commit. The workflow publishes a signed build provenance attestation (Sigstore) and attaches the DLL and its SHA-256 to the GitHub release.

Tumblify 1.0:

- Native build ID: `tumblify-native-1.0.0-box3d-f36d061` (returned by `bp_version()`)
- Box3D: commit `f36d061ba26998c87cb7dc593a4065aaa03fb7eb` with the changes in `vendor/box3d`
- SHA-256 of `box3d_blender.dll`: `35581bf7abec8b538c3e71943e3c9c78c5a81f58148d2306de4437d7112feae2`

To check that a DLL was built by this repository's workflow:

```powershell
gh attestation verify box3d_blender.dll --repo ATFFC/tumblify
```

## Packaging the extension

Copy the DLL to `src/Tumblify/native/bin/box3d_blender.dll` and run Blender's extension builder:

```powershell
blender --command extension build --source-dir src\Tumblify --output-dir dist
blender --command extension validate dist\tumblify-1.0.0.zip
```

Install the resulting ZIP by dragging it into Blender, or from Edit > Preferences > Get Extensions > Install from Disk.
