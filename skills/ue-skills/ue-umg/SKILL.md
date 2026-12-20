---
name: ue-umg
description: 在虚幻工程里创建和修改 UMG 界面。主路线是编辑工程 UIWidgets 目录下的 JSON 文件、由 WidgetJsonBridge 插件自动重建 Widget Blueprint（支持布局、属性、事件绑定）；UI Component、命名槽、显式编译等 JSON 路线做不到的部分走官方 MCP 的 UMGToolSet。每次新建或实质修改界面，默认同时产出交互文档（每个 WBP 一份，按节点写"程序要接哪些节点、哪个节点接什么事件"），除非用户明确说不要文档。当需要新建界面、调整布局、修改控件属性、绑定控件事件，或用户提到 UMG / Widget Blueprint / UIWidgets / WBP 时触发。
---

# UE 界面（UMG）

## 两条路线

| | JSON 路线（主） | MCP 路线（补充） |
|---|---|---|
| 怎么用 | 编辑 `<项目>/UIWidgets/**/*.json` | 调 `UMGToolSet` 的 MCP 工具 |
| 真源 | JSON 文件 | 资产本身 |
| 一次改整棵树 | ✅ 一个文件搞定 | ❌ 每个控件一次调用 |
| 版本管理 | ✅ git 友好 | ❌ 改的是 `.uasset` |
| 事件绑定 | ✅ `events` 字段 | ✅ |
| UI Component / 命名槽 / 显式编译 | ❌ | ✅ |

默认走 JSON 路线。只有要加 UI Component、命名槽内容，或需要拿编译错误详情时才切 MCP。

## 每次都要产出的交互文档

`<项目>/Docs/UI/<WBP名>.md` 一份，除非用户明确说不要。只回答一件事：**拼这个界面的人希望程序接哪些节点**。不写业务数据从哪来、何时刷新、已实现/未实现、函数签名、调色板。

结构与逐节写法见 [references/ui-handoff-doc.md](references/ui-handoff-doc.md)。只交付了 JSON/资产、没来得及写文档时，明确说「文档待补」，不要默默省略。

## JSON 路线

前提：`.uproject` 已启用 `WidgetJsonBridge`，且**编辑器开着**（插件靠 1 秒 ticker 轮询文件）。

```
<项目>/UIWidgets/UI/HUD/WBP_X.json   ↔   /Game/UI/HUD/WBP_X.uasset
```

放入即创建；资产已存在则**重建整棵 WidgetTree**。Designer 里手工改 + Ctrl+S 会反写 JSON；两边同时改会落 `xxx_editor_conflict.json`，主文件保留 JSON 版本，需人工合并。

```json
{
  "schemaVersion": 1,
  "designSizeMode": "Desired",
  "root": {
    "class": "/Script/UMG.CanvasPanel", "className": "CanvasPanel",
    "name": "Root_Canvas", "isVariable": false, "properties": {},
    "children": [
      {
        "class": "/Script/UMG.TextBlock", "className": "TextBlock",
        "name": "Text_Title", "isVariable": false,
        "properties": { "Text": "标题", "Justification": "Center" },
        "slot": {
          "class": "/Script/UMG.CanvasPanelSlot", "className": "CanvasPanelSlot",
          "properties": { "LayoutData": {
            "offsets":   {"left": -150, "top": 60, "right": 300, "bottom": 40},
            "anchors":   {"min": {"x": 0.5, "y": 0}, "max": {"x": 0.5, "y": 0}},
            "alignment": {"x": 0.5, "y": 0}
          } }
        }
      }
    ]
  }
}
```

### 五条不能违反的

1. **未知属性名会让整次导入失败**（不静默跳过）。改陌生属性前先查 `Saved/WidgetJsonBridge/PropertySchema/`。
2. **`name` 就是对象名**，改名等于新建控件（动画与事件绑定都按名字索引）。不要用「类名_」开头：`Border_Frame` 在 Hierarchy 里显示成 `Border`，代码按面板上的名字找就找不到，且编译期不报错。
3. **`Overlay` 里的填充类控件（图标、遮罩、变暗层）显式写 `HAlign_Fill` / `VAlign_Fill`**——`OverlaySlot` 默认是 Left/Top，空 `properties` 不是 Fill。
4. **删 JSON 节点 = 删控件；删 JSON 文件不删资产**，后者要在 Content Browser 手动删。
5. **写结构体对象（`FSlateBrush` 等）必须在顶层加 `"structMode": "object"`**；`contentHash` 由插件维护，不要手写。

改完先读 `<项目>/Saved/WidgetJsonBridge/Errors/`，**没有新错误文件才算导入成功**。

其余细节全部在 [references/json-bridge.md](references/json-bridge.md)：完整字段、属性值格式、槽位默认对齐值与 `offsets` 语义、事件绑定、嵌入子 WBP、无编辑器批量改资产、用 refPath 直读资产验收。

## MCP 路线

动手前先读 `../ue-mcp/SKILL.md` 与 `../ue-mcp/references/pitfalls.md`；`UMGToolSet` 的工具清单与用法见 [references/umg-toolset.md](references/umg-toolset.md)。

主流程：`CreateWidgetBlueprint` 建资产 → `AddWidget` 加控件 → `ObjectTools.list_properties` 拿准确属性名 → `set_properties` → `CompileWidgetBlueprint` 验证。

## 参考

- [references/ui-handoff-doc.md](references/ui-handoff-doc.md) — 交互文档模板与写法（默认必出的交付物）
- [references/json-bridge.md](references/json-bridge.md) — JSON 全量格式、实测属性、槽位默认值、插件限制、无编辑器改资产
- [references/umg-toolset.md](references/umg-toolset.md) — 官方 UMGToolSet 工具清单
