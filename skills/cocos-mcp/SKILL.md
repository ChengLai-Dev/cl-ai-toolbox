---
name: cocos-mcp
description: 通过 funplay_cocos MCP 操作正在运行的 Cocos Creator 编辑器（建节点、加组件、改属性、造预制体、改工程设置、刷新资源、截图验证）。Use when 需要用 MCP 改 Cocos 场景或工程、execute_javascript 报错、save-scene 失败、组件不生效、预制体实例异常时。
---

# Cocos MCP 使用手册

## Quick start

```js
// scene 上下文：操作场景节点（cc 对象）
// editor 上下文：操作资源库、工程设置、编辑器消息
await tools.funplay_cocos.execute_javascript({
  context: 'scene',
  expected_context: '<project_id>:<instance_id>',   // 必填，从 get_project_info 拿
  code: `return await (async () => { ... })();`,     // 必须包 IIFE
});
```

## 硬规矩（违反必出事）

1. **每次调用都带 `expected_context`**，值是 `project_id:instance_id`。编辑器重启后 `instance_id` 会变，重新取。
2. **代码必须包在 `return await (async () => { ... })();` 里**。`scene`、`C` 这类名字在场景脚本全局里可能已被占用，否则报 `Identifier already declared`。
3. **不要在场景脚本里 `node.destroy()` / `cc.instantiate()` 做结构性修改**。这会绕过编辑器的节点登记，之后 `save-scene` 永久报 `Cannot read properties of null (reading '__editorExtras__')` 或 `'_enabled'`，只能重启编辑器。结构性操作只用编辑器消息：`create-component`、`duplicate-node`、`set-property`、`create-prefab`。
4. **`node.addComponent('X')` 不会写进场景文件**。必须 `scene/create-component`，否则只在内存里，保存即丢。
5. **`set-property` 要用节点 uuid + `components.<下标>.<属性>`**。用组件自身 uuid + `属性名` 会返回 `false`（静默失败）。
6. **Sprite 先设 `sizeMode = CUSTOM` 再赋 `spriteFrame`**，否则节点尺寸会被改成图片原始尺寸；赋完再 `setContentSize` 兜底。
7. **新增文件后必须 `asset-db/refresh-asset`**，否则没有 uuid，场景引用不到。
8. **改设计分辨率用 `project/set-config`**，手写 `settings/v2/packages/project.json` 会被编辑器覆盖。
9. **结构性修改后立刻 `save-scene` 并校验文件**（解析 `.scene` JSON 看字段），不要连续做多步再保存。
10. **破坏性操作前先确认**：删节点、重启编辑器、覆盖场景，都要先问用户。

## Workflows

### 给节点加自定义组件

```js
await Editor.Message.request('scene', 'create-component', { uuid: node.uuid, component: 'HealthBar' });
// 然后赋 @property 引用，再 save-scene
```

### 改组件属性（含资源引用）

```js
// 普通值
await Editor.Message.request('scene', 'set-property', {
  uuid: labelNode.uuid, path: 'components.1.string', dump: { type: 'String', value: '设置' },
});
// 资源引用
await Editor.Message.request('scene', 'set-property', {
  uuid: iconNode.uuid, path: 'components.1.spriteFrame',
  dump: { type: 'cc.SpriteFrame', value: { uuid: '<frame-uuid>' } },
});
```

### 从节点生成预制体

```js
await Editor.Message.request('scene', 'create-prefab', node.uuid, 'db://assets/prefabs/X.prefab'); // 位置参数！
```

### 验证

- 场景：`capture_scene_screenshot`（窗口必须可见，先 `ShowWindow(hwnd, 9)` + `SetForegroundWindow`，再按 `F` 适配视图）
- 脚本：`run_script_diagnostics`，**忽略引擎 `cc.d.ts` 的报错**，只看 `assets/` 下的文件
- 保存结果：直接解析 `.scene` JSON 校验字段

## 什么时候别用 MCP

纯文本改动（TS 代码、配置 JSON、场景里的简单字段）直接改文件更快更准。改 `.scene` 文件前必须**关掉该场景**，否则编辑器下次保存会覆盖。

详细消息签名、dump 格式、报错对照表见 [REFERENCE.md](REFERENCE.md)。
