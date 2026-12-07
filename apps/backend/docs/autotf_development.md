# autotf 开发文档

> Terraform 配置安全检测与管理模块
>
> 所属项目：NetSentinel · Phase 2

---

## 目录

- [模块概述](#模块概述)
- [后端接口](#后端接口)
- [前端接口调用](#前端接口调用)
- [鉴权说明](#鉴权说明)
- [Management Commands](#management-commands)
- [已知问题](#已知问题)
- [待开发](#待开发)

---

## 模块概述

`autotf` 负责 Terraform 配置文件的托管与安全检测，核心流程：

**上传 / 编写配置 → 发起全量或手动扫描 → 生成检测报告 → 通过后方可 apply**

扫描工具由 `autotf_init` 登记（terraform_validate、tflint、checkov、tfsec、trivy）。terraform 路径由 `settings.TF_BIN` 提供：读环境变量 `TF_BIN`，未设置时用 PATH 里的 `terraform`。每个工具在独立临时目录中运行；任一工具运行失败或输出无法解析时，扫描状态记为 `failed`，不允许 apply。

---

## 后端接口

所有接口前缀：`/api/autotf/`

鉴权方式：`Authorization: Bearer <access_token>`（HTML / PDF 接口除外，见[鉴权说明](#鉴权说明)）

### 配置管理

| Method   | Endpoint                                       | 说明                                             |
| -------- | ---------------------------------------------- | ------------------------------------------------ |
| `GET`    | `/api/autotf/users/<user_pk>/tf-configs/`      | 当前用户配置列表（含报告摘要）                   |
| `POST`   | `/api/autotf/users/<user_pk>/tf-configs/`      | 上传 `.tf` 文件（multipart） |
| `POST`   | `/api/autotf/users/<user_pk>/tf-configs/text/` | 在线编写配置（JSON body）    |
| `GET`    | `/api/autotf/tf-configs/<config_pk>/`          | 配置详情                                         |
| `PUT`    | `/api/autotf/tf-configs/<config_pk>/`          | 更新配置（文件、文本或名称）       |
| `DELETE` | `/api/autotf/tf-configs/<config_pk>/`          | 删除配置（级联删除报告）                         |
| `GET`    | `/api/autotf/tf-configs/<config_pk>/content/`  | 查看配置文件原始内容                             |

#### POST `/users/<user_pk>/tf-configs/` — 上传文件

```
Content-Type: multipart/form-data

name: string        # 配置备注名（同一用户下唯一）
file: .tf 文件
```

#### POST `/users/<user_pk>/tf-configs/text/` — 在线编写

```json
{
  "name": "my-config",
  "content": "resource \"null_resource\" \"example\" {}"
}
```

#### PUT `/tf-configs/<config_pk>/` — 更新

```
# 更新文件（multipart）
file: .tf 文件

# 更新文本（JSON）
{ "content": "..." }

# 仅改名（JSON）
{ "name": "new-name" }
```

---

### 扫描工具

| Method | Endpoint                | 说明               |
| ------ | ----------------------- | ------------------ |
| `GET` | `/api/autotf/tf-tools/` | 普通用户查看已启用工具，管理员查看全部 |
| `POST` | `/api/autotf/tf-tools/` | 管理员创建工具 |
| `PATCH` / `DELETE` | `/api/autotf/tf-tools/<tool_id>/` | 管理员更新或删除工具 |

响应示例：

```json
{
  "status": "success",
  "data": [{ "id": 1, "name": "terraform_validate", "version": "1.14.7" }]
}
```

---

### 扫描

| Method | Endpoint                                          | 说明                           |
| ------ | ------------------------------------------------- | ------------------------------ |
| `POST` | `/api/autotf/tf-configs/<config_pk>/scan/`        | 全量扫描（使用所有已启用工具） |
| `POST` | `/api/autotf/tf-configs/<config_pk>/scan/manual/` | 手动扫描（指定工具子集）       |

手动扫描总会加上 `terraform_validate`（启用时），不论是否在 `tool_ids` 中；工具列表接口里它的 `is_required` 为 `true`，前端锁定勾选。

#### POST `/scan/manual/` body

```json
{ "tool_ids": [1] }
```

扫描响应（两者相同）：

```json
{
  "status": "success",
  "data": {
    "id": 1,
    "status": "done",
    "tools": [{ "id": 1, "name": "terraform_validate", "version": "1.14.7" }],
    "result": {
      "summary": { "high": 0, "medium": 0, "low": 0 },
      "tools": {
        "terraform_validate": { "items": [] }
      }
    },
    "scanned_at": "2026-03-27T10:00:00Z"
  }
}
```

---

### 检测报告

| Method   | Endpoint                                          | 鉴权      | 说明                                  |
| -------- | ------------------------------------------------- | --------- | ------------------------------------- |
| `GET`    | `/api/autotf/tf-configs/<config_pk>/report/`      | Bearer    | 报告 JSON（含完整 findings）          |
| `DELETE` | `/api/autotf/tf-configs/<config_pk>/report/`      | Bearer    | 删除报告；自动重置 `is_scanned=False` |
| `GET`    | `/api/autotf/tf-configs/<config_pk>/report/html/` | `?token=` | 网页版报告（新标签页打开）            |
| `GET`    | `/api/autotf/tf-configs/<config_pk>/report/pdf/`  | `?token=` | PDF 下载（实时生成，不落盘）          |

---

### Apply / Destroy

| Method | Endpoint                                      | 说明                                 |
| ------ | --------------------------------------------- | ------------------------------------ |
| `POST` | `/api/autotf/tf-configs/<config_pk>/apply/`   | `terraform init` + `apply`           |
| `POST` | `/api/autotf/tf-configs/<config_pk>/destroy/` | `terraform init` + `destroy`         |

apply 前置条件（不满足返回 `400`）：扫描报告状态为 `done`；`is_scanned=True`（扫描后未改内容）；报告包含 `terraform_validate`（该工具启用时）；HIGH 数为 0。destroy 只要求 state 中有资源。

每份配置有一个持久工作目录 `AUTOTF_STATE_DIR/<config_id>/`（默认 `apps/backend/terraform-state/`，可用环境变量 `AUTOTF_STATE_DIR` 修改），保存 `terraform.tfstate` 和 provider 缓存，apply / destroy 都在其中执行。配置详情和列表返回 `managed_resources`（state 中的托管资源数）和 `last_apply_action`（`apply` / `destroy`）。

- state 中还有资源时不能删除配置，须先 destroy；删除配置时一并删除其工作目录
- `autotf_clear` 在有配置仍托管资源时拒绝执行，`--force` 可强制
- 配置若自己声明了远程 backend，state 不在本地，`managed_resources` 为 0，上述保护不生效

---

## 前端接口调用

测试页面：`http://localhost:5173/autotf`

文件：`apps/frontend/src/views/AutoTFView.vue`

| 节               | 操作                                        | 对应后端接口                                                   |
| ---------------- | ------------------------------------------- | -------------------------------------------------------------- |
| 1. Login         | 获取 JWT token                              | `POST /api/auth/token/`                                        |
| 2. Tools         | 查看可用工具及 ID                           | `GET /api/autotf/tf-tools/`                                    |
| 3. Configs       | 列表 / 上传文件 / 在线编写                  | `GET` `POST` `/users/:id/tf-configs/`                          |
| 4. Config Detail | 详情 / 查看内容 / 更新 / 删除               | `GET` `PUT` `DELETE` `/tf-configs/:id/`                        |
| 5. Scan          | 全量扫描 / 手动扫描（选择工具）          | `POST /tf-configs/:id/scan/` `.../scan/manual/`                |
| 6. Report        | JSON 报告 / 删除 / HTML 新标签页 / PDF 下载 | `GET` `DELETE` `/report/` `.../report/html/` `.../report/pdf/` |

> HTML 报告链接和 PDF 下载链接由 `computed` 自动拼接当前 `configId` 和 `token`，无需手动填写。

---

## 鉴权说明

所有 REST API 接口使用 `Authorization: Bearer <access_token>` Header 鉴权。

**HTML / PDF 报告接口**为浏览器直接导航（`<a target="_blank">`），无法设置 Header，改用 Query Param：

```
GET /api/autotf/tf-configs/<pk>/report/html/?token=<access_token>
GET /api/autotf/tf-configs/<pk>/report/pdf/?token=<access_token>
```

后端通过 `rest_framework_simplejwt.tokens.AccessToken` 校验 token，owner 检查与其他接口一致。

---

## Management Commands

在 `apps/backend/` 目录下使用仓库虚拟环境执行。

### `autotf_init` — 初始化

首次部署或清库后执行。

```bash
../../.venv/bin/python manage.py autotf_init
```

执行内容：

1. 创建 `apps/backend/terraform/` 目录（Django FileField 上传目录）
2. 调用 `settings.TF_BIN version -json` 读取版本号
3. 登记或更新 `terraform_validate`、`tflint`、`checkov`、`tfsec`、`trivy` 的工具版本、命令和解析规则

输出示例：

```
Directory ready: /path/to/backend/terraform
Created tool: terraform_validate v1.14.7
```

---

### `autotf_clear` — 清库

清空所有 autotf 数据，**开发环境重置用**。

```bash
../../.venv/bin/python manage.py autotf_clear
```

执行内容：

1. 删除所有 `ScanReport`
2. 删除所有 `TerraformConfig`
3. 删除所有 `TerraformTool`
4. 删除 `apps/backend/terraform/` 和 `AUTOTF_STATE_DIR` 下的上传文件及 state

输出示例：

```
Deleted directory: /path/to/backend/terraform
Cleared: 3 reports, 3 configs, 1 tools
```

---

### 典型开发流程

```bash
cd apps/backend
../../.venv/bin/python manage.py migrate

# 初始化工具
../../.venv/bin/python manage.py autotf_init

# 启动后端
../../.venv/bin/python manage.py runserver 8090

# 在另一个终端从仓库根目录启动前端
cd apps/frontend
pnpm dev
```

---

## 已知问题

### checkov 没有严重级别（2026-12 发现，当前用规则清单定级）

**现象**：开源版 checkov 不提供规则的严重级别：SARIF 输出里每条结果都是 `level: error`，JSON 输出里 `severity` 为 `None`。严重级别只有接入 Prisma Cloud（需要 API key）才有。原先按 SARIF level 映射，checkov 的每条结果都成了 HIGH。即使是已经做过加固的配置（非 root、只读文件系统、资源限制、探针齐全），也会因为 "Image should use digest"、"Image Pull Policy should be Always" 之类的问题被判为 HIGH，导致开启 checkov 后几乎无法 apply。

**当前处理（试行）**：SARIF 工具也支持 `severity_map`，按 规则 ID → `*` 默认值 → SARIF level 的顺序决定级别。checkov 的默认表在 `autotf/checkov_severity.py`：

- 清单内的规则为 HIGH，会阻止 apply：容器逃逸 / 宿主机访问（特权容器、hostNetwork/PID/IPC、allowPrivilegeEscalation、docker socket、CAP_SYS_ADMIN）、RBAC 通配符、IAM `*:*`、对公网开放的 SSH / RDP / 数据库 / S3、硬编码凭据
- 其余规则为 MEDIUM，只展示，不阻止 apply

`autotf_init` 和迁移 `0008_checkov_severity_map` 会写入这份默认表；迁移只处理 `severity_map` 为空的 checkov 记录。上线后在「TF Tools」管理页直接编辑 checkov 的 `severity_map`（JSON）即可调整，不用改代码。

**待观察**：清单是否过宽或过窄，要在实际使用中根据被挡住和漏掉的情况调整。如果以后接入 Prisma Cloud 或换用自带严重级别的工具，可以去掉这份清单。

### apply 后 terraform state 丢失（已修复）

原先 apply 在临时目录中执行，`terraform.tfstate` 随目录删除：同一配置无法重复 apply（资源 already exists），修改后的 apply 不会更新或删除旧资源，也无法 destroy。现改为每份配置一个持久工作目录，并新增 destroy，见 [Apply / Destroy](#apply--destroy)。限制：state 只在本机，多实例部署时需改用远程 backend。

### 手动扫描可以不包含 terraform_validate（已修复）

原先只选 checkov / trivy 等安全扫描器时，语法错误的配置可能报 0 条并通过 apply 前的检查。现在手动扫描总会加上 `terraform_validate`，该工具启用时，apply 要求报告包含它。

---

## 待开发

暂无。已知问题见 [已知问题](#已知问题)。
