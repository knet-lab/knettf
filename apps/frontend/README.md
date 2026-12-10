# NetSentinel 前端

This template should help get you started developing with Vue 3 in Vite.

## Recommended IDE Setup

[VS Code](https://code.visualstudio.com/) + [Vue (Official)](https://marketplace.visualstudio.com/items?itemName=Vue.volar) (and disable Vetur).

## Recommended Browser Setup

- Chromium-based browsers (Chrome, Edge, Brave, etc.):
  - [Vue.js devtools](https://chromewebstore.google.com/detail/vuejs-devtools/nhdogjmejiglipccpnnnanhbledajbpd)
  - [Turn on Custom Object Formatter in Chrome DevTools](http://bit.ly/object-formatters)
- Firefox:
  - [Vue.js devtools](https://addons.mozilla.org/en-US/firefox/addon/vue-js-devtools/)
  - [Turn on Custom Object Formatter in Firefox DevTools](https://fxdx.dev/firefox-devtools-custom-object-formatters/)

## Type Support for `.vue` Imports in TS

TypeScript cannot handle type information for `.vue` imports by default, so we replace the `tsc` CLI with `vue-tsc` for type checking. In editors, we need [Volar](https://marketplace.visualstudio.com/items?itemName=Vue.volar) to make the TypeScript language service aware of `.vue` types.

## 本地开发

使用 `package.json` 声明的 Node.js 版本（`^20.19.0 || >=22.12.0`）及 pnpm 10.27.0。在 `apps/frontend/` 执行：

```bash
pnpm install --frozen-lockfile
pnpm dev
```

本地 `.env` 设置 `VITE_API_BASE=/api`、`VITE_WS_BASE=`。开发页面默认运行在 5173 端口，Vite 将 `/api` 和 `/ws` 代理到 `127.0.0.1:8090`。可在启动 Vite 时用进程环境变量 `DEV_BACKEND` 指定其他后端地址。后端启动步骤见[项目 README](../../README.md#本地开发环境)。

```bash
pnpm build        # 类型检查并构建到 dist/
pnpm type-check   # 仅检查 Vue 和 TypeScript 类型
pnpm lint         # 运行 oxlint 和 ESLint，并修复可自动修复的问题
```

生产环境由 Django 提供构建后的前端。路由定义位于 `src/router/index.ts`，站内手册入口为 `/help`。
