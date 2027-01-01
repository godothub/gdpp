# Godot AOT & Extension

**GDPP** compiles GDScript and C# into native binaries.

- Enable the plugin and export with one click.
- Run scripts as native code for better performance.
- Build for desktop, mobile, and the web.
- Extend GDScript with new syntax.
- Combine code from the GDScript and C# ecosystems in one project.

## Performance Results

We ran these tests on a Mac mini with a 10-core Apple M4 and 16 GB of memory, using macOS 27.3.1 and the official Godot 4.8 editor and export templates.

### GDScript

| Workload | Stock Godot | GDPP AOT | Relative performance |
| --- | ---: | ---: | ---: |
| Matrix multiplication | 3.052 s | 27.773 ms | 10,988.97% |
| 2D test case | 15.534 μs/frame | 0.182 μs/frame | 8,535.16% |
| Local dictionary reads and writes with fixed keys | 18.334 ms | 61 μs | 30,055.74% |
| Non-capturing lambda | 4.159 ms | 17 μs | 24,464.71% |
| Update and sum a small `Array[int]` | 3.246 ms | 32 μs | 10,143.75% |
| Short method in the same script | 4.907 ms | 75 μs | 6,542.67% |
| Integer arithmetic with branches | 1.618 ms | 78 μs | 2,074.36% |
| Update a `Vector2` and sum its squared lengths | 3.000 ms | 214 μs | 1,401.87% |

### GDScript / C# Interop

| Workload | Stock Godot | GDPP AOT | Relative performance |
| --- | ---: | ---: | ---: |
| GDScript → C# (Call by name) | 43.219 ns | 30.672 ns | 140.91% |
| C# → GDScript (Call by name) | 187.750 ns | 32.984 ns | 569.21% |
| GDScript → C# (Callable) | 43.422 ns | 28.344 ns | 153.20% |
| C# → GDScript (Callable) | 121.656 ns | 35.984 ns | 338.08% |
| GDScript → C# (Pass and update an array) | 315.297 ns | 119.578 ns | 263.67% |
| C# → GDScript (Pass and update an array) | 443.094 ns | 118.109 ns | 375.16% |
| GDScript → C# (Short loop in a static method) | 43.142 ns | 2.475 ns | 1,743.13% |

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

To run the same source directly in stock Godot, declare the alias as `const PartType = Part`.

## Plugin Support

Use the **GDPP Plugins** panel or a YAML configuration to compile and export a GDScript plugin for other Godot projects. Those projects can use the exported plugin without installing GDPP or a C++ compiler.

**Game exports** compile the GDScript and C# addons your game uses into the project library. They preserve script paths and UIDs and skip editor-only scripts. Godot loads GDExtensions and independently distributed plugins as usual.

**Standalone addon exports** compile the selected plugin's editor entry point and tools. For an editor-only plugin, set `roles: [editor]` on a desktop target. The ZIP keeps `plugin.cfg` and the `.gd` interfaces Godot needs to recognize the plugin. The native library runs the plugin logic.

### Export in the editor

Enable GDPP and open the **GDPP Plugins** bottom panel. Select an installed plugin or enter an external source directory. Edit the generated YAML to choose targets and compilers, import or save a configuration, then click **Inspect** to view its configuration and script inventory or **Export** to compile and package it. The target field overrides `build.targets`. Separate multiple names with commas.

The panel works in macOS, Windows, and Linux editors without a separate `gdpp` command-line installation. Install the compiler or toolchain required by your target platform before exporting.

### Export from the command line

Download and extract `gdpp-compiler.zip` from Release. Keep its directory structure intact. Run the program for your system, or add its directory to `PATH`.

```text
linux/x86_64/gdpp          # glibc 2.35 or later
windows/x86_64/gdpp.exe    # Windows 10 or later
```

Save the example below as `my_plugin.yaml`, set your plugin directory, target platforms, and compilers, then run these commands.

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
- Set `godot.executable` to the Godot program name. Omit `path` when the executable is in `PATH`. Otherwise, set it to the executable's directory. Set `target_version` to the target Godot version, such as `"4.7"`.
- Configure your target platforms under `targets`. Set `compiler` to a full path or a program name in `PATH`. On Windows, use `cl.exe` or MinGW64's `g++.exe`. For Android, set the `ndk` directory.
- Select target names with `build.targets` or the command's `--targets` option. Separate multiple names with commas, for example `--targets macos,android`.

MSVC requires Windows. To target macOS or iOS, use Xcode on macOS. For Android, use the NDK. For the web, use Emscripten.

## Debugging and profiling

Use the **Debug** and **Profiler** tabs in the bottom GDPP panel to run compiled scripts. Debug builds support GDScript breakpoints and variable inspection. Profile builds use optimized code. Release exports keep private crash symbols separately from the shipped game.

The linker includes the runtime features each build needs. Release supports script execution, error reporting, and optional crash capture. Profile adds performance data collection. Debug adds breakpoints, stepping, and variable inspection. All three modes share the SDK core. The editor and CLI select the appropriate entry point automatically.

## Crossing Boundaries

GDScript code that makes frequent engine calls may not see a significant performance improvement. We are also optimizing GDPP's compilation process to reduce boundary crossings as one way to improve performance.

## License

1. The code in this repository is GDPP Community Edition. It is fully open source and free under the [MIT License](https://github.com/godothub/gdpp/blob/main/LICENSE).
2. GDPP Community Edition uses the `1.x` series. Professional Edition uses `2.x` and `3.x`. Professional Edition is free for individual users, including small indie game teams that are not organized as companies. If you need additional commercial support or represent a company, organization, or institution, please [contact us](mailto:contact@godothub.com).
