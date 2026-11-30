# 主题包（.amatheme）

主题包是 Ama Monster OS 的整窗换肤文件：一个 zip，包含 `theme.json` 和图片/音效资源，**不含任何代码**。导入时在内存里校验，全部通过后才写入插件数据目录。

## 文件结构

```text
neon-night.amatheme
├─ theme.json
├─ wall.png            # 壁纸（可选）
├─ preview.png         # 预览图（可选）
├─ tick.ogg            # 选取音效（可选）
└─ icons/
   ├─ web.png          # 每个房间一个图标（可选）
   └─ steam.png
```

`theme.json`：

```json
{
  "format": "ama.theme.pack",
  "version": 2,
  "id": "neon-night",
  "name": "霓虹夜",
  "author": "mintpixiu",
  "license": "CC-BY-4.0",
  "layout": "phone",
  "tokens": {
    "ink": "#f2f4ff",
    "muted": "#9aa3c7",
    "accent": "#7c5cff",
    "paper": "#12131cee",
    "card": "#1b1d2bcc",
    "line": "#ffffff22",
    "radius": 22,
    "blur": 18,
    "alpha": 0.82
  },
  "assets": {
    "wallpaper": "wall.png",
    "preview": "preview.png",
    "sound": "tick.ogg",
    "icons": {
      "web": "icons/web.png",
      "steam": "icons/steam.png"
    }
  }
}
```

## 规则

- **颜色**只收 `#rrggbb` 或 `#rrggbbaa`，不接收任意 CSS 字符串。
- **数值**：`radius` 0–40，`blur` 0–40，`alpha` 0.2–1.0，超出会被夹到范围内。
- **布局**：`desktop` 或 `phone`；`phone` 会把窗口收窄成手机比例、侧栏改成顶部图标条。
- **图标房间 id**：`home` / `web` / `steam` / `codex` / `tokens` / `food` / `studio` / `core` / `bridge` / `about`；未知 id 会被忽略。
- **资源**：图片只收 PNG / JPG / WebP（单张 ≤ 1.2MB），音效只收 OGG / WAV / MP3（≤ 1MB）。
- **大小**：zip ≤ 4MB，最多 40 个条目，解压后 ≤ 12MB。
- **主题数量**：最多 30 个。

## 安全边界

- 压缩包里的文件不会被执行；`theme.json` 只当数据解析。
- 文件名不会按压缩包里的路径落盘：壁纸固定为 `wallpaper.*`，音效固定为 `sound.*`，图标固定为 `icons/<房间id>.*`。
- 拒绝路径穿越（`..`）、绝对路径、反斜杠、符号链接、加密条目和重名条目。
- 文件内容要和扩展名匹配（PNG 头、RIFF/WEBP、OggS、ID3 等）。

## 使用

1. 打开 **外观（Studio）→ 主题库**。
2. 点 **导入 .amatheme** 选择主题包；导入成功后会自动应用。
3. 已安装主题可以 **应用 / 导出 / 删除**；导出会重新生成可分享的 `.amatheme`。
4. **退出主题** 会清除当前主题，但保留已安装的主题包。

导入后的主题保存在插件数据目录的 `themes/<id>/` 下，当前选择记录在 `theme_active.json`。删除主题时，如果它正在使用，会同时退出该主题。

## 入口

| 入口 | 作用 |
|---|---|
| `ama_theme_list` | 列出已安装主题和当前主题 |
| `ama_theme_import` | 从 base64 数据校验并安装主题包 |
| `ama_theme_apply` | 应用（空 id 为退出）并返回配色与图片 data URL |
| `ama_theme_delete` | 删除一个主题包 |
| `ama_theme_export` | 把已安装主题重新打包为 base64 `.amatheme` |

这些入口只给面板使用，已设置 `agent_hidden`，不会出现在 AI 的工具列表里。
