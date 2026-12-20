# Cocos MCP 参考

## 上下文与工具选择

| 需求 | 工具 | context |
|---|---|---|
| 改场景节点、读运行时 cc 对象 | `execute_javascript` | `scene` |
| 资源库、工程设置、编辑器消息 | `execute_javascript` | `editor` |
| 结构化读场景 | `get_hierarchy` / `get_scene_info` | — |
| 资源查询 | `list_assets` / `inspect_asset` | — |
| 截图 | `capture_scene_screenshot` / `capture_editor_screenshot` | — |
| 脚本诊断 | `run_script_diagnostics` | — |

`Editor` 在 `scene` 上下文里也能用，可以直接 `Editor.Message.request`。

## 常见编辑器消息

```js
// 资源
Editor.Message.request('asset-db', 'refresh-asset', 'db://assets');
Editor.Message.request('asset-db', 'query-assets', { pattern: 'db://assets/**', ccType: 'cc.SpriteFrame' });
Editor.Message.request('asset-db', 'create-asset', 'db://assets/prefabs', null);   // 建目录

// 场景
Editor.Message.request('scene', 'save-scene');
Editor.Message.request('scene', 'create-component', { uuid, component: 'Xxx' });
Editor.Message.request('scene', 'set-property', { uuid, path, dump });
Editor.Message.request('scene', 'create-prefab', nodeUuid, 'db://assets/prefabs/X.prefab');
Editor.Message.request('scene', 'duplicate-node', [uuids]);

// 工程
Editor.Message.request('project', 'set-config', 'project', 'general.designResolution.width', 720);
Editor.Message.request('project', 'set-config', 'project', 'general.designResolution.height', 1280);
```

消息不存在时返回 `Message does not exist: <包> - <消息>`；参数签名不对时通常返回 `null` 或 `false`，**不要当成功**。

## set-property 的路径规则

- 组件属性：`uuid` = **节点** uuid，`path` = `components.<下标>.<属性名>`
- 组件下标 = 属性面板里从上往下的顺序（`UITransform` 通常占 0）
- `dump.type`：字符串 `'String'`，资源 `'cc.SpriteFrame'` / `'cc.JsonAsset'`，结构体 `'cc.Vec3'` 等

## 预制体

- 生成：`create-prefab`，参数是**位置参数** `(nodeUuid, url)`，传对象会静默返回 null
- **实例在场景里只序列化「根节点壳 + 覆盖记录」**（`cc.PrefabInfo` + `cc.PrefabInstance.propertyOverrides`），子节点不在场景文件里
- **`set-property` 改实例的子节点不会生成覆盖记录**（只在内存生效，保存即丢）。只有节点级 `_name` / `_lpos` / `_lrot` / `_euler` 会被自动记录
- **手写覆盖记录**（可行，已验证）：场景 JSON 里必须满足
  1. 文件根是 `cc.SceneAsset`，别被结构化改写过滤掉
  2. 场景节点的 `cc.PrefabInfo.nestedPrefabInstanceRoots` 列出全部实例根节点
  3. `TargetInfo.localID` 填**目标自己的 fileId 单元素数组**（引擎的 targetMap 是扁平的，不是路径）
  4. `propertyOverrides` 里加 `CCPropertyOverrideInfo`：`propertyPath: ['string']`、`['spriteFrame']` 等，资源值用 `{__uuid__, __expectedType__}`
- 解散实例：`Editor.Message.request('scene', 'unlink-prefab', nodeUuid)` 把实例变回普通节点（内容保留）
- 改完场景 JSON 后要 `asset-db/refresh-asset` 再 `open-scene`，否则读到的是 library 里的旧缓存，会报 `is not a scene`

## 报错对照

| 报错 | 含义 | 处理 |
|---|---|---|
| `Identifier 'x' has already been declared` | 全局变量残留 | 整段包进 async IIFE |
| `Cannot read properties of null (reading '__editorExtras__')` | 场景内存已脏（脚本里 destroy/instantiate） | 保存已不可用，重启编辑器；磁盘文件通常没坏 |
| `Cannot read properties of null (reading '_enabled')` | 同上，更严重 | 同上 |
| `Message does not exist` | 消息名写错 | 查本文档或换等价消息 |
| `set-property` 返回 `false` | 路径格式不对 | 改用节点 uuid + `components.N.prop` |
| 截图报 `visible, non-minimized window required` | 编辑器窗口被遮挡/最小化 | `ShowWindow(hwnd, 9)` + `SetForegroundWindow`，再按 `F` |
| `run_script_diagnostics` 几十个错 | 引擎 `cc.d.ts` 自身问题 | 只看 `assets/` 下的文件 |

## 重启编辑器

```powershell
Get-Process CocosCreator | Stop-Process -Force
Start-Process -FilePath "<编辑器>\CocosCreator.exe" -ArgumentList '--project="<项目路径>"'
```

参数必须是 `--project="..."`（带等号和引号），写成 `--project <path>` 启动的是 Dashboard。

重启前可删 `temp/scene/cache/`，避免编辑器把脏内存再加载回来。

## 截图流程

```powershell
Add-Type '...ShowWindow/SetForegroundWindow...'
[Win]::ShowWindow($hwnd, 9); [Win]::SetForegroundWindow($hwnd)
```
然后向场景视图发一次 `F`（Fit），再调用截图工具。

## 直接改场景文件（JSON）

- **必须先把场景关掉**：打开另一个场景（编辑器会先保存当前场景再切换），再改文件；改完 `asset-db/refresh-asset` 再打开。场景开着时改文件，下次保存会被覆盖。
- 文件是**扁平数组**，根是 `cc.SceneAsset`；节点/组件用 `__id__`（数组下标）互引，插入/删除要重排全部引用
- 适合：改文字、颜色、坐标、简单属性、预制体覆盖记录
- 不适合：加节点、加组件、从零造预制体实例（组件用 `create-component`，预制体用 `create-prefab` 更稳）
