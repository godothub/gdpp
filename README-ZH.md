# Godot AOT & Extension

**GDPP** 可以将 GDScript / C# 编译为二进制：

- 简单易用：启用插件后一键导出
- 高性能：编译为原生代码和二进制
- 跨平台：支持 桌面/移动/Web 平台
- 语法拓展：更强大的 GDScript 语言
- 融合共生：让 GDScript 与 C# 生态相融

## 性能数据

以下测试数据基于 Mac mini M4（10 核）/ 16 GB 内存，系统为 macOS 27.3.1，采用官方 Godot 4.8 和导出模板。

### GDScript

| 场景 | Godot 原版 | GDPP AOT | 相对性能 |
| --- | ---: | ---: | ---: |
| 矩阵乘法 | 3.052 s | 27.773 ms | 10,988.97% |
| 2D 测试案例 | 15.534 μs/帧 | 0.182 μs/帧 | 8,535.16% |
| 局部字典固定键读写 | 18.334 ms | 61 μs | 30,055.74% |
| 调用无捕获 Lambda | 4.159 ms | 17 μs | 24,464.71% |
| 小型 `Array[int]` 循环更新与累加 | 3.246 ms | 32 μs | 10,143.75% |
| 同脚本短方法调用 | 4.907 ms | 75 μs | 6,542.67% |
| 整数分支运算 | 1.618 ms | 78 μs | 2,074.36% |
| `Vector2` 更新与长度平方累加 | 3.000 ms | 214 μs | 1,401.87% |

### GDScript / C# 互调用

| 场景 | Godot 原版 | GDPP AOT | 相对性能 |
| --- | ---: | ---: | ---: |
| GDScript → C#（按名称调用） | 43.219 ns | 30.672 ns | 140.91% |
| C# → GDScript（按名称调用） | 187.750 ns | 32.984 ns | 569.21% |
| GDScript → C#（Callable） | 43.422 ns | 28.344 ns | 153.20% |
| C# → GDScript（Callable） | 121.656 ns | 35.984 ns | 338.08% |
| GDScript → C#（传入并修改数组） | 315.297 ns | 119.578 ns | 263.67% |
| C# → GDScript（传入并修改数组） | 443.094 ns | 118.109 ns | 375.16% |
| GDScript → C#（静态方法中的短循环） | 43.142 ns | 2.475 ns | 1,743.13% |

## 快速开始

1. 将 `gdpp.zip` 解压到项目根目录，得到 `addons/gdpp`，然后启用插件
2. 确保本地有 C++ 编译器，例如 MSVC(Windows)
3. 导出项目，等待编译的进度条完成

## 语法拓展

GDPP 实现的 GDScript 以官方版本为兼容目标，同时计划提供更多语法支持。如果您发现兼容性问题、或者想对更完善的 GDScript 语法规划提出建议，欢迎通过 [issue](https://github.com/godothub/gdpp/issues) 向我们反馈。

### 跨脚本使用 `Script` 常量作为类型

在 GDPP 中，指向类的 `Script` 常量可在其他脚本的类型标注、`is` 检查和 `as` 转换中使用。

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

要在原生 Godot 中直接运行同一份源码，可将声明写为 `const PartType = Part`。

## 插件支持

可以使用 **GDPP Plugins** 面板或 YAML 配置，将 GDScript 插件导出为编译好的 GDPP 插件，安装到其他 Godot 项目中使用。使用导出的插件无需安装 GDPP 或 C++ 编译器。

**导出游戏**时，GDPP 将游戏使用的 GDScript 和 C# 插件合编到项目库，保留脚本路径和 UID，跳过仅供编辑器使用的脚本。Godot 继续加载 GDExtension 和已独立发布的插件。

**导出插件**时，GDPP 编译选定插件的编辑器入口和工具脚本。纯编辑器插件可在桌面目标下设置 `roles: [editor]`。ZIP 保留 `plugin.cfg` 和 Godot 识别插件所需的 `.gd` 接口，业务代码在原生库中执行。

### 在编辑器中导出

启用 GDPP 后，打开底部的 **GDPP Plugins** 面板，选择项目中的插件，或填写外部插件目录。面板会生成 YAML 配置；可以修改目标平台和编译器、导入或保存配置，然后点击 **Inspect** 查看配置与脚本清单，点击 **Export** 编译并打包。目标名称输入框可覆盖 YAML 的 `build.targets`，多个名称用逗号分隔。

macOS、Windows 和 Linux 编辑器均可使用该面板，无需单独安装 `gdpp` 命令行程序。导出前需安装目标平台所需的编译器或工具链。

### 使用命令行导出

从 Release 下载并解压 `gdpp-compiler.zip`，保持完整的目录结构，使用对应系统的程序；也可以将程序所在目录加入 `PATH`。

```text
linux/x86_64/gdpp          # glibc 2.35 起
windows/x86_64/gdpp.exe    # Windows 10 起
```

将下方示例保存为 `my_plugin.yaml`，修改插件目录、目标平台和编译器配置，然后执行：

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

- `plugin.source` 填原始插件目录，`output.directory` 填导出目录；相对路径以 YAML 所在目录为基准。
- `godot.executable` 填 Godot 程序名；已加入 `PATH` 时无需填写 `path`，否则填写程序所在目录。`target_version` 填目标 Godot 版本，如 `"4.7"`。
- 在 `targets` 下配置所需平台的编译器。`compiler` 可填完整路径，也可填 `PATH` 中的程序名；Windows 可使用 `cl.exe` 或 MinGW64 的 `g++.exe`。Android 填写 `ndk` 目录。
- `build.targets` 选择要导出的目标名称，也可用命令中的 `--targets` 指定；多个名称用逗号分隔，如 `--targets macos,android`。

导出目标需要相应工具链：MSVC 使用 Windows，macOS/iOS 使用 macOS 和 Xcode，Android 使用 NDK，Web 使用 Emscripten。

## 调试与性能分析

在底部 GDPP 面板的**调试**和**性能**页运行编译后的脚本。调试构建支持 GDScript 断点和变量查看，性能构建使用优化后的代码。Release 导出将私有崩溃符号与交付的游戏分开保存。

运行库按构建模式链接所需功能：Release 保留脚本执行、错误报告和可选崩溃捕获；Profile 增加性能采集；Debug 增加断点、单步和变量查看。SDK 共享核心代码，编辑器和 CLI 自动选择对应入口。

## 跨越边界

如果 GDScript 代码涉及频繁的引擎调用，可能不会带来显著的性能提升。我们也在优化 GDPP 的编译过程以减少跨越边界的行为，这是性能改进的方向之一。

## 许可证

1. 本仓库里的代码为 GDPP 社区版，遵守 [MIT](https://github.com/godothub/gdpp/blob/main/LICENSE) 协议，完全开源免费。
2. GDPP 社区版使用 `1.x` 版本号，区别于专业版的 `2.x/3.x` 版本。专业版对于个人用户（包括非企业形式的独游小团体）免费使用。如果需要额外的商业支持，或者你是企业、单位和机构等类型的用户，请[联系我们](mailto:contact@godothub.com)。
