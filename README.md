# Microsoft YaHei Replacer

无损替换、恢复与还原 Windows 11 的**微软雅黑（Microsoft YaHei / Microsoft YaHei UI）**。
工具通过注册表重定向加载自定义字体，不修改系统原版字体文件，`sfc /scannow` 可正常通过。

## 安装

需要 Windows 11、Python `>= 3.11` 和 [`uv`](https://docs.astral.sh/uv/)：

```powershell
uv tool install .
```

不全局安装也可以在仓库目录直接运行 `uv run yahei-replacer`。

## 交互式菜单（推荐）

直接运行，先选语言（`English` / `简体中文`），再从主菜单选择需要的操作（制作/打包字体包、部署、查看状态与检查、查看字体信息、更新后重应用、还原）：

```powershell
yahei-replacer
```

执行构建或部署前会先做校验和预览；遇到需要管理员权限的操作，若当前为普通终端会直接打印对应的管理员命令。

## 命令行速查

以下三种场景均分为两步：先用 `build` 生成 `.\bundle`，再用管理员权限执行 `apply .\bundle` 并重启。

### 场景 A：已有现成的 `msyh.ttc` / `msyhbd.ttc` / `msyhl.ttc`

1. 打包成带校验清单的 Font Bundle（普通权限）：

```powershell
yahei-replacer build --ttc-dir "D:\fonts\yahei-ttc" -o .\bundle
```

2. 预览将要修改的内容：

```powershell
yahei-replacer apply .\bundle --dry-run
```

3. 在**管理员终端**（或 Windows 11 `sudo`）执行部署，然后**手动重启 Windows**：

```powershell
yahei-replacer apply .\bundle
```

> 若字体已包含 `Microsoft YaHei` 和 `Microsoft YaHei UI` 两个字面（`inspect` 显示 `2 face(s)`），直接用 `--ttc-dir` 原样校验打包即可，不会重编译或破坏字形。

### 场景 B：用普通 TTF/OTF 或可变字体制作

```powershell
# 单个可变字体（自动生成 Regular 400 / Bold 700 / Light 290）
yahei-replacer build --font .\MyFont-VF.ttf -o .\bundle

# 或者分别指定三个字重
yahei-replacer build --regular .\Reg.ttf --bold .\Bold.ttf --light .\Light.ttf -o .\bundle
```

### 场景 C：多字体混排（使用 `recipe.toml`）

```powershell
yahei-replacer init-recipe --template multi -o .\recipe.toml
yahei-replacer build .\recipe.toml -o .\bundle
```

最简 `recipe.toml` 示例（全部可用配置块和选项见 [recipe.example.toml](recipe.example.toml)）：

```toml
schema_version = 1
fallback = ["cjk", "latin"] # 必须写在文件顶部

[[layers]]
id = "latin"
file = "./fonts/Inter-VF.ttf"

[[layers]]
id = "cjk"
[layers.weights]
regular = "./fonts/CJK-Regular.otf"
bold = "./fonts/CJK-Bold.otf"
light = "./fonts/CJK-Light.otf"

[[routing]]
layer = "latin"
categories = ["ascii", "latin"]

[[routing]]
layer = "cjk"
categories = ["cjk", "cjk_ext", "cjk_punct", "fullwidth", "kana", "hangul"]
```

## 维护与还原

```powershell
yahei-replacer status                    # 快速查看状态、是否待重启、是否被更新重置
yahei-replacer doctor                    # 全面检查问题与实际加载字体
yahei-replacer re-apply                  # [管理员] Windows 更新重置后一键重应用
yahei-replacer restore                   # [管理员] 还原默认雅黑
yahei-replacer restore --reset-registry  # [管理员] 状态文件损坏或丢失时紧急重置
```

其他常用辅助命令：

- `yahei-replacer inspect <字体文件>`：查看字体信息、TTC 索引、可变轴和字符覆盖。
- `build --check`：只做校验，不写输出文件；缺字重时可加 `--allow-partial-weights`。
- `apply` / `re-apply` / `restore` 都支持 `--dry-run` 预览。

## 注意事项

- 若 `%LOCALAPPDATA%\Microsoft\Windows\Fonts` 里装有 `msyh*.ttc`，可能会覆盖系统级重定向；运行 `doctor` 会提示。
- 直接按硬编码路径打开 `C:\Windows\Fonts\msyh*.ttc` 的少数应用，以及开机/WinRE 启动字体（`msyh_boot.ttf`）不在修改范围内。