# Godot AOT & Extension

**GDPP** compiles GDScript and C# into native binaries.

- Enable the plugin and export with one click.
- Run scripts as native code for better performance.
- Build for desktop, mobile, and the web.
- Extend GDScript with new syntax.
- Combine code from the GDScript and C# ecosystems in one project.

## Performance Results

| Workload | GDScript | GDPP AOT | Relative performance |
| --- | ---: | ---: | ---: |
| Matrix multiplication | 3.064 s | 30.397 ms | 10,080.53% |
| 2D test case | 17.776 μs/frame | 0.140 μs/frame | 12,697.14% |

> Note: These results were measured on a Mac mini with a 10-core M4 and 16 GB of memory, running macOS 26.6.2 with the official Godot 4.7.2 editor and export templates.

## Quick Start

1. Extract `gdpp.zip` into the project root to create `addons/gdpp`, then enable the plugin.
2. Make sure a C++ compiler is installed locally, such as MSVC on Windows.
3. Export the project and wait for the compilation progress bar to complete.

## Syntax Extensions

GDPP's GDScript implementation aims to stay compatible with Godot's official version. We also plan to add more syntax extensions. If you find a compatibility issue or have a suggestion for a new extension, please [open an issue](https://github.com/godothub/gdpp/issues).

### Use a `Script` constant as a type across scripts

In GDPP, a `Script` constant that refers to a class can be used in another script's type annotations, `is` checks, and `as` casts.

```gdscript
# model.gd
class Part extends RefCounted: pass
const PartType: Script = Part
```

```gdscript
# consumer.gd
const Model = preload("res://model.gd")

func as_part(value: Variant) -> Model.PartType:
    return value as Model.PartType
```

To run the same source directly in Godot 4.7.2, declare the alias as `const PartType = Part`.

## Plugin Support

Use the **GDPP Plugins** panel or a YAML configuration to export a GDScript plugin as a compiled GDPP plugin for use in other Godot projects. Using the exported plugin requires neither GDPP nor a C++ compiler. The package retains `.gd` interface files for resource references and public APIs; plugin logic runs in the native library.

**Game exports** compile the GDScript and C# addons your game uses into the project library. They preserve script paths and UIDs and skip editor-only scripts. Godot loads GDExtensions and independently distributed plugins as usual. You can [select dynamic dependencies or require native scripts](docs/PROJECT_BUILD.md#插件编译范围).

**Standalone addon exports** compile the selected plugin's editor entry point and tools. For an editor-only plugin, set `roles: [editor]` on a desktop target. The ZIP keeps `plugin.cfg` and the `.gd` interfaces Godot needs to recognize the plugin. The native library runs the plugin logic.

### Export in the editor

Enable GDPP and open the **GDPP Plugins** bottom panel. Select an installed plugin or enter an external source directory. Edit the generated YAML to choose targets and compilers, import or save a configuration, then click **Inspect** to view its configuration and script inventory or **Export** to compile and package it. The target field overrides `build.targets`; separate names with commas.

The panel works in macOS, Windows, and Linux editors without a separate `gdpp` command-line installation. Install the compiler or toolchain required by your target platform before exporting.

### Export from the command line

Download and extract `gdpp-compiler.zip` from Release. Keep its directory structure intact. Run the program for your system, or add its directory to `PATH`.

```text
linux/x86_64/gdpp          # glibc 2.35 or later
windows/x86_64/gdpp.exe    # Windows 10 or later
```

Save the example below as `my_plugin.yaml`, set your plugin directory, target platforms, and compilers, then run:

```sh
gdpp inspect my_plugin.yaml
gdpp build my_plugin.yaml --targets windows-msvc
```

```yaml
schema_version: 1
plugin:
  source: ./addons/my_plugin
godot:
  executable: godot
  # path: /opt/godot
  target_version: "4.7"
build:
  targets: [windows-msvc]
output:
  directory: ./dist
targets:
  windows-msvc:
    platform: windows
    architecture: x86_64
    compiler: cl.exe
  macos:
    platform: macos
    architecture: universal
    compiler: clang++
  android:
    platform: android
    architecture: arm64
    ndk: /opt/android-ndk
```

- Set `plugin.source` to your source plugin directory and `output.directory` to the export directory. Relative paths resolve from the YAML directory.
- Set `godot.executable` to the Godot program name. Omit `path` when it is in `PATH`; otherwise, set it to the executable's directory. Set `target_version` to the target Godot version, such as `"4.7"`.
- Configure your target platforms under `targets`. Set `compiler` to a full path or a program name in `PATH`; on Windows, use `cl.exe` or MinGW64's `g++.exe`. For Android, set the `ndk` directory.
- Select target names with `build.targets` or the command's `--targets` option. Separate multiple names with commas, for example `--targets macos,android`.

Each export target needs its toolchain: MSVC uses Windows, macOS/iOS use macOS and Xcode, Android uses the NDK, and Web uses Emscripten. Exporting preserves your original plugin.

## Debugging and profiling

Use the **Debug** and **Profiler** tabs in the bottom GDPP panel to run compiled scripts. Debug builds support GDScript breakpoints and variable inspection; Profile builds use optimized code. Release exports keep private crash symbols separately from the shipped game.

Runtime features are selected at link time: Release keeps script execution, error reporting, and optional crash capture; Profile adds performance collection; Debug adds breakpoints, stepping, and variable inspection. The SDK shares its core code, and the editor and CLI select the corresponding entry point automatically.

The bundled Host SDK keeps native function and source-line information for crash reconstruction. Clang and GCC SDKs omit native local-variable and type details to reduce download size; GDScript debugging uses its own diagnostics interface. MSVC SDKs retain full embedded CodeView information. When building GDPP itself, select `-DGDPP_SDK_NATIVE_SYMBOLS=full` (or `--native-symbols full` for an SDK builder) if full native SDK debugging information is needed.

## Crossing Boundaries

GDScript code that makes frequent engine calls may not see a significant performance improvement. We are also optimizing GDPP's compilation process to reduce boundary crossings as one way to improve performance.

## License

1. The code in this repository is GDPP Community Edition. It is fully open source and free under the [MIT License](https://github.com/godothub/gdpp/blob/main/LICENSE).
2. GDPP Community Edition uses the `1.x` version series, while Professional Edition uses `2.x`. Professional Edition is free for individual users, including small indie game teams that are not organized as companies. If you need additional commercial support or represent a company, organization, or institution, please [contact us](mailto:contact@godothub.com).
