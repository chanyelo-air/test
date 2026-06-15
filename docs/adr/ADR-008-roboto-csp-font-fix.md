# ADR-008: 修复 Roboto 字体 CSP 违规 — 彻底阻断 Google Fonts 外部加载

## Status
Accepted

## Context

### 问题现象
OpsPlatform 浏览器控制台大量报 CSP 违规错误：

```
Refused to load the font 'https://fonts.gstatic.com/s/roboto/v51/KFOmCnqEu92Fr1Mu4mxP...' 
because it violates the following Content Security Policy directive: 
"font-src 'self' data:".
```

### 根因链
1. `asciinema-player` v3.15.1（终端会话录像回放组件）在运行时**动态注入** `<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto...">` 到 `document.head`
2. Google Fonts 返回的 CSS 包含 `@font-face { src: url(https://fonts.gstatic.com/s/roboto/v51/...) }`
3. 浏览器解析后尝试下载 `fonts.gstatic.com` 字体文件
4. CSP 策略 `font-src 'self' data:` 阻止了外部字体加载
5. 现有的 `TerminalCastPlayer.vue:20-31` 中 MutationObserver 存在**竞态条件**：
   - Observer 在 `createAsciinemaPlayer()` 调用前启动（L58）
   - Observer 在 `createAsciinemaPlayer()` 调用后被**立即关闭**（L73）
   - 但 asciinema-player 内部使用 SolidJS 响应式框架，`onMount` 回调在 `create()` 返回**之后**才异步执行，此时 `<link>` 尚未注入
   - 因此 Observer 关闭后，SolidJS 的 `onMount` 才注入 Google Fonts `<link>`，Observer 已无法拦截

### 现有基础设施
| 项目 | 状态 |
|------|------|
| `@fontsource/roboto` v5.2.10 | ✅ 已安装，`fonts.css` 中 import latin 400/500/700 |
| `@fontsource/inter` v5.2.8 | ✅ 已安装，自托管 Inter 字体 |
| CSP `font-src 'self' data:` | ✅ csp.ts / nginx.conf / security_headers.py 三处一致 |
| 全局 CSS `--el-font-family` | ✅ 包含 `Roboto` 回退 |
| 项目文档策略 | ✅ 明确声明「不引用 Google Fonts CDN」 |

### 约束条件
- **必须保持** CSP `font-src 'self' data:` 不变（不放宽 CSP）
- **必须自托管**所有字体（不依赖 Google CDN）
- CSP 三处必须保持一致：`csp.ts`、`nginx.conf`、`security_headers.py`
- 不影响 asciinema-player 播放功能的正常运行
- 遵循 `AGENTS.md` 规定的 multi-agent 协作流程

---

## Decision

**选用方案 A：应用级持久化 MutationObserver（Application-Level Persistent Font Blocker）**

在应用 bootstrap 阶段启动一个**全生命周期**的 MutationObserver，拦截并移除 Google Fonts 相关的 `<link>` 和 `<style>` 元素。相比于组件级临时 Observer，此方案无竞态条件。

---

## Alternatives Considered

### 方案 A：应用级持久化 MutationObserver ✅ （推荐）

**思路：** 在 `main.ts` bootstrap 时启动 MutationObserver，在整个应用生命周期内持续监听 `document.head`，拦截 Google Fonts 相关 DOM 注入。

**实施：**
1. 新建 `frontend/src/utils/blockGoogleFonts.ts` 工具函数
2. 在 `main.ts` bootstrap 调用 `blockGoogleFonts()`，启动 Observer
3. 移除 `TerminalCastPlayer.vue` 中原有的组件级 observer（冗余）
4. CSP 不变

**优点：**
- ✅ 无竞态条件 — Observer 始终存活
- ✅ 不需要修改 CSP（维持严格策略）
- ✅ 无新增 npm 依赖
- ✅ 同时拦截 `<link>` 和 `<style>` 中的 `@import url(https://fonts.googleapis.com...)`
- ✅ 覆盖任意组件、任意时机注入的 Google Fonts
- ✅ 代码简洁（~30 行），维护成本极低
- ✅ 实施后 `@fontsource/roboto` 自托管字体正常工作，用户体验无影响

**缺点：**
- ⚠️ 一个常驻 MutationObserver（CPU 开销可忽略：仅在 head 子节点变更时触发）
- ⚠️ 治标不治本（库自身行为未修复，但 OpsPlatform 层面已杜绝外部请求）

---

### 方案 B：`postinstall` 脚本硬修补 asciinema-player 源码

**思路：** 在 `package.json` 中添加 `postinstall` 脚本，用 `sed`/`node` 修补 asciinema-player 的打包文件，移除 Google Fonts 注入代码。

**缺点：**
- ❌ asciinema-player 内部代码是 SolidJS 编译产物，字体 URL 可能由多段字符串拼接生成，难以可靠匹配
- ❌ `npm update asciinema-player` 后补丁可能失效
- ❌ CI 中增加脆弱环节
- ❌ 补丁逻辑与库版本强耦合

---

### 方案 C：放宽 CSP 允许 Google Fonts ❌（不推荐）

**思路：** 修改 CSP `font-src` 指令为 `font-src 'self' data: https://fonts.gstatic.com`，并添加 `style-src` 中 `https://fonts.googleapis.com`。

**缺点：**
- ❌ 违反项目文档明确声明的「不引用 Google Fonts CDN」策略
- ❌ 扩大 CSP 攻击面
- ❌ 外部依赖 — Google CDN 不可用时字体缺失
- ❌ 隐私合规风险（用户 IP 泄露给 Google）
- ❌ 需同步修改 3 处 CSP（csp.ts + nginx.conf + security_headers.py）

---

### 方案 D：CSS `@font-face` 优先级覆盖

**思路：** 利用已加载的 `@fontsource/roboto` 自托管 `@font-face` 规则覆盖 Google Fonts 的同名规则（浏览器选取第一个匹配的 `@font-face`）。

**缺点：**
- ❌ `@fontsource/roboto` 的 `@font-face` 在 CSS 中先声明的确会被先匹配，但 Google Fonts `<link>` 注入后浏览器**仍会执行网络请求**下载字体文件
- ❌ CSP 错误仍会出现（网络请求被 CSP 阻止时触发 console error）
- ❌ 不能阻止 Google Fonts `<link>` 的网络请求，只是字体渲染可能不受影响
- ❌ CSP violation 报告仍然会大量产生

---

## Consequences

### 正面影响
- **彻底消除 CSP 违规日志**：不再有 `fonts.googleapis.com` / `fonts.gstatic.com` 的请求
- **保持严格 CSP**：`font-src 'self' data:` 不变，安全态势不降级
- **自托管一致性**：所有字体（Inter + Roboto）均由 `@fontsource` 提供，经 Vite 打包到 `/assets`
- **兼容未来**：任何第三方库注入的 Google Fonts 链接均被拦截
- **用户体验无影响**：asciinema-player 控制栏使用自托管 Roboto，渲染效果一致

### 负面影响
- 一个长期运行的 MutationObserver（CPU 开销可忽略：仅在 `document.head` 子节点变更时触发回调，Google Fonts 注入场景极少）
- 在 `document.head` DOM 变更频繁的场景下（例如 devtools 扩展），可能触发少量多余回调

### 风险评估
| 风险 | 概率 | 影响 | 缓解措施 |
|------|------|------|----------|
| asciinema-player 未来版本更改注入方式 | 低 | 低 | Observer 同时监听 `<link>` 和 `<style>` 两种注入途径 |
| Observer 回调中移除节点导致其他逻辑异常 | 极低 | 低 | 仅移除 `href.includes('fonts.googleapis.com')` 的特定节点 |
| 性能影响（Observer 持续运行） | 极低 | 极低 | 仅在 `head` 子节点变更时触发，几乎无开销 |

---

## 变更文件清单

### 新建文件

| 文件 | 说明 |
|------|------|
| `frontend/src/utils/blockGoogleFonts.ts` | Google Fonts 拦截工具函数 |

```typescript
// frontend/src/utils/blockGoogleFonts.ts
/**
 * 启动 MutationObserver 拦截 asciinema-player（及其他第三方库）
 * 动态注入的 Google Fonts <link>/<style>，确保 CSP font-src 'self' 策略一致性。
 *
 * 该 Observer 在整个应用生命周期内保持活跃，不主动断开。
 */
export function blockGoogleFonts(): void {
  const observer = new MutationObserver((mutations) => {
    for (const m of mutations) {
      for (const node of m.addedNodes) {
        // 拦截 <link rel="stylesheet" href="https://fonts.googleapis.com/...">
        if (node instanceof HTMLLinkElement && node.href.includes('fonts.googleapis.com')) {
          node.remove()
        }
        // 拦截 <style> 中的 @import url("https://fonts.googleapis.com/...")
        if (
          node instanceof HTMLStyleElement &&
          node.textContent?.includes('fonts.googleapis.com')
        ) {
          node.remove()
        }
      }
    }
  })

  // 启动时先清理已存在的 Google Fonts 节点（处理热更新 / 动态导入场景）
  document.head.querySelectorAll('link[href*="fonts.googleapis.com"]').forEach((el) => el.remove())
  document.head.querySelectorAll('style').forEach((el) => {
    if (el.textContent?.includes('fonts.googleapis.com')) el.remove()
  })

  observer.observe(document.head, { childList: true })
}
```

### 修改文件

| 文件 | 变更类型 | 变更说明 |
|------|----------|----------|
| `frontend/src/main.ts` | 修改 | 在 `bootstrap()` 中调用 `blockGoogleFonts()` |
| `frontend/src/components/TerminalCastPlayer.vue` | 修改 | 移除组件级 MutationObserver（`blockGoogleFontLinks` / `unblockGoogleFontLinks`）及相关变量 |

### 不变文件

| 文件 | 说明 |
|------|------|
| `frontend/csp.ts` | CSP 策略**无需修改** |
| `frontend/nginx.conf` | CSP 策略**无需修改** |
| `backend/app/middleware/security_headers.py` | CSP 策略**无需修改** |
| `frontend/src/styles/fonts.css` | 已正确导入 `@fontsource/roboto`，无需修改 |
| `frontend/src/styles/global.css` | `--el-font-family` 已包含 `Roboto` 回退，无需修改 |
| `frontend/package.json` | 无需新增 npm 依赖 |

---

## CSP 策略评估

**当前 CSP：**
```
font-src 'self' data:;
```

此策略完全正确，无需修改：
- `'self'` 覆盖 Vite 构建产物中 `/assets/` 下的自托管字体文件（`@fontsource/inter` 和 `@fontsource/roboto` woff2）
- `data:` 覆盖 `data:application/font-woff;...` 格式的内联字体
- 外部 Google Fonts CDN 请求被正确阻止，符合安全策略

---

## 组件交互变更

```mermaid
sequenceDiagram
    participant Boot as main.ts bootstrap
    participant Util as blockGoogleFonts.ts
    participant MO as MutationObserver
    participant Head as document.head
    participant TC as TerminalCastPlayer.vue
    participant AP as asciinema-player
    participant GF as Google Fonts CDN

    Note over Boot: 应用启动
    Boot->>Util: blockGoogleFonts()
    Util->>Head: 清理已存在的 Google Fonts 节点
    Util->>MO: observer.observe(head, {childList: true})
    Note over MO: Observer 全生命周期保持活跃

    Note over Boot: 用户打开会话录像回放
    TC->>TC: mountPlayer() → createAsciinemaPlayer()
    AP->>AP: SolidJS onMount 异步回调
    AP->>Head: 尝试注入 <link href="https://fonts.googleapis.com/...">
    MO->>Head: 检测到新增 <link> 包含 fonts.googleapis.com
    MO->>Head: node.remove() 移除 <link>
    AP-->>GF: ❌ 请求被阻断（CSP 层面根本不发起网络请求）
    Note over GF: 无任何外部请求

    Note over AP: asciinema-player 使用自托管 Roboto 渲染控制栏
```

---

## 部署影响评估

### 构建产物变化
| 指标 | 变更前 | 变更后 | 增量 |
|------|--------|--------|------|
| 新增 JS 源码 | - | `blockGoogleFonts.ts` ~30 行 | +~800B |
| `main.ts` 增加行数 | - | 2 行（import + 调用） | 忽略 |
| `TerminalCastPlayer.vue` 减少行数 | 17 行（observer 相关） | 移除 | -17 行 |
| Vite build 产物大小 | - | 增量可忽略 | < 1KB gzip |
| Docker 镜像体积 | - | 无变化 | 0 |

### 运行时行为
- 应用启动时执行一次 `document.head.querySelectorAll` 扫描（清理由 HMR 或缓存遗留的 Google Fonts 节点）
- MutationObserver 仅在 `document.head` 子节点增加时触发（极少触发）
- 不影响 asciinema-player 的播放、暂停、快进等核心功能
- asciinema-player 控制栏使用自托管 Roboto 字体渲染，视觉效果无差异

### Docker 镜像影响
无变化。字体文件（`@fontsource/roboto` woff2）已在当前构建中存在。

---

## 回滚方案

### 回滚步骤
1. 撤销 `frontend/src/main.ts` 中 `blockGoogleFonts()` 调用
2. 撤销 `frontend/src/components/TerminalCastPlayer.vue` 中 observer 移除
3. 删除 `frontend/src/utils/blockGoogleFonts.ts`
4. 重新构建和部署

### 回滚风险
- 回滚后 CSP 违规错误重新出现
- 不影响核心业务功能（仅为 console 告警）

### 验证方式
1. 打开任意项目，进入「安全审计 → 会话录像回放」
2. 打开浏览器 DevTools Console
3. 确认无 CSP violation 报告（关键词：`fonts.gstatic.com`、`fonts.googleapis.com`、`font-src`）
4. 确认 asciinema-player 控制栏文字正常渲染（自托管 Roboto）
5. 打开 Network 面板，确认无 `fonts.googleapis.com` 或 `fonts.gstatic.com` 请求

---

## 相关文档

- [系统架构](./系统架构.md) §6 Web 终端架构
- [安全架构](./安全架构.md) §9.4 会话录像回放
- [部署架构](./部署架构.md) §5 认证与安全架构
