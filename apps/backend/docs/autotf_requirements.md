# autotf 模块需求文档

> Terraform 配置安全检测与管理模块
>
> 所属项目：NetSentinel · Phase 2

---

## 目录

- [模块概述](#模块概述)
- [数据模型](#数据模型)
- [功能需求](#功能需求)
- [API 接口清单](#api-接口清单)
- [业务规则与约束](#业务规则与约束)
- [代码结构规范](#代码结构规范)

---

## 模块概述

`autotf` 负责 Terraform 配置文件的托管与安全检测，核心流程为：

**上传 / 编写配置 → 发起全量或手动扫描 → 生成检测报告 → 通过后方可 apply**

---

## 数据模型

### `TerraformConfig` — Terraform 配置

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | AutoField PK | 主键 |
| `owner` | ForeignKey → User | 配置归属用户 |
| `name` | CharField(255) | 配置备注名 |
| `file` | FileField | 上传的 `.tf` 文件，存服务器磁盘 |
| `is_scanned` | BooleanField | 是否已完成至少一次扫描，默认 `False` |
| `created_at` | DateTimeField | 创建时间，auto_now_add |
| `updated_at` | DateTimeField | 最后修改时间，auto_now |
| `last_apply_*` | 操作、时间、状态、输出 | 最近一次 apply 或 destroy |

> `is_scanned` 为 `False` 时，禁止该配置被 apply。

---

### `TerraformTool` — 可用扫描工具

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | AutoField PK | 主键 |
| `name` | CharField(255) | 工具名称，唯一，如 `tfsec`、`checkov` |
| `version` | CharField(50) | 工具版本，如 `0.58.0` |
| `is_enabled` | BooleanField | 是否对用户开放，默认 `True` |
| `created_at` | DateTimeField | 创建时间，auto_now_add |

> 管理员可通过平台 TF Tools 页面维护工具。工具记录还保存执行命令、初始化命令、输出格式和解析映射。普通用户可从已启用的工具中选择。

---

### `ScanReport` — 检测报告

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | AutoField PK | 主键 |
| `config` | OneToOneField → TerraformConfig | 对应的配置，归属由配置的 owner 决定 |
| `tools` | ManyToManyField → TerraformTool | 本次扫描使用的工具集合 |
| `status` | CharField(20) | `pending` / `running` / `done` / `failed` |
| `result` | JSONField | 结构化扫描结果，见下方格式约定 |
| `scanned_at` | DateTimeField | 最后扫描时间，由服务层写入 |

> **当前实现：每份配置只对应一条 ScanReport**，重新扫描时直接覆盖（update or create）。

#### `result` JSON 格式约定

```json
{
  "summary": {
    "high": 3,
    "medium": 5,
    "low": 2
  },
  "tools": {
    "tfsec": {
      "items": [
        {
          "rule_id": "AWS001",
          "severity": "HIGH",
          "description": "S3 bucket has logging disabled",
          "location": "main.tf:12"
        }
      ]
    },
    "checkov": {
      "items": []
    }
  }
}
```

---

## 功能需求

### F1 — 配置文件管理

#### F1.1 上传配置文件

- 用户通过 multipart 上传 `.tf` 文件
- 创建 `TerraformConfig` 记录，`is_scanned` 初始为 `False`
- 上传完成后可发起全量或手动扫描
- 同一用户下配置名不可重复

#### F1.2 在线编写配置

- 用户通过 JSON 提交 `name` 和 `content`
- 后端将内容写入文件后保存，流程同上传

#### F1.3 修改配置

- 支持更新配置文件内容（上传新文件或在线编辑）
- 更新内容后将 `is_scanned` 重置为 `False`，需要重新扫描。只改名称时保留扫描状态。

#### F1.4 查看配置列表

- 返回当前用户下所有配置
- 每条记录包含：`id`、`name`、`is_scanned`、`created_at`、`updated_at`
- 如果该配置存在 `ScanReport`，附带报告的 `status` 和 `scanned_at`

#### F1.5 查看配置详情

- 返回单份配置的完整信息
- 包含：配置基本信息 + `is_scanned` 状态 + 当前报告的 `status` / `result.summary`（如有）

#### F1.6 删除配置

- 删除配置时级联删除报告，并清理上传文件和工作目录。本地 state 中仍有托管资源时须先 destroy。

---

### F2 — 扫描工具管理

#### F2.1 获取可用工具列表

- 普通用户查看已启用工具，管理员可查看全部
- 供用户在手动触发扫描时选择工具

---

### F3 — 安全扫描

#### F3.1 全量扫描

- 触发时机：通过 `POST /api/autotf/tf-configs/<pk>/scan/` 触发
- 使用所有 `is_enabled=True` 的工具
- 流程：
  1. 将 `file` 内容写入临时目录
  2. 依次调用每个工具，解析输出
  3. 合并结果写入 `ScanReport.result`
  4. 更新 `ScanReport.status` 为 `done` / `failed`
  5. 扫描产出结果（`status=done`）后将 `TerraformConfig.is_scanned` 置为 `True`，无论 findings 是否有问题

#### F3.2 用户手动触发扫描

- 用户可选择工具子集（必须是已启用工具的子集）手动触发
- 流程同 F3.1，使用选中的已启用工具，并自动加入已启用的 `terraform_validate`
- 扫描完成后同样覆盖旧报告

---

### F4 — 检测报告

#### F4.1 查看报告总览

- 返回 `result.summary`：high / medium / low 各工具汇总数量

#### F4.2 查看各工具详细结果

- 返回 `result.tools` 下各工具的 `items` 详情

#### F4.3 下载 PDF 报告

- 用户点击下载时**实时生成** PDF，不存盘
- PDF 内容包含：配置名、扫描时间、使用工具、summary、各工具详细 findings

#### F4.4 删除检测报告

- 用户可以删除某份配置的检测报告
- 删除后，将 `TerraformConfig.is_scanned` 重置为 `False`
- 用户**无权修改** `ScanReport` 的任何字段，报告只能由扫描流程生成

---

### F5 — Apply 保护

- Apply 要求存在已完成的报告、`is_scanned=True`，且 HIGH 数为 0。启用 `terraform_validate` 时报告须包含该工具。前置条件不满足时返回 HTTP 400。
- 每份配置使用 `AUTOTF_STATE_DIR/<id>/` 保存状态。Destroy 要求本地 state 中存在托管资源。

---

## API 接口清单

### 配置管理

| Method | Endpoint | 说明 |
|--------|----------|------|
| `GET` | `/api/autotf/users/<pk>/tf-configs/` | 当前用户配置列表 |
| `POST` | `/api/autotf/users/<pk>/tf-configs/` | 上传配置文件（multipart） |
| `POST` | `/api/autotf/users/<pk>/tf-configs/text/` | 在线编写配置（JSON） |
| `GET` | `/api/autotf/tf-configs/<pk>/` | 配置详情 |
| `PUT` | `/api/autotf/tf-configs/<pk>/` | 更新配置（上传新文件或更新文本） |
| `DELETE` | `/api/autotf/tf-configs/<pk>/` | 删除配置 |

完整请求格式与工具管理接口见[开发文档](autotf_development.md#后端接口)。

### 扫描

| Method | Endpoint | 说明 |
|--------|----------|------|
| `GET` | `/api/autotf/tf-tools/` | 可用工具列表 |
| `POST` | `/api/autotf/tf-configs/<pk>/scan/` | 全量扫描 |
| `POST` | `/api/autotf/tf-configs/<pk>/scan/manual/` | 手动扫描，提交 `tool_ids` |

### 报告

| Method | Endpoint | 说明 |
|--------|----------|------|
| `GET` | `/api/autotf/tf-configs/<pk>/report/` | 查看检测报告（总览 + 各工具详情） |
| `DELETE` | `/api/autotf/tf-configs/<pk>/report/` | 删除检测报告（同步重置 `is_scanned` 如无报告） |
| `GET` | `/api/autotf/tf-configs/<pk>/report/pdf/` | 下载 PDF 报告（实时生成） |

### Apply / Destroy

| Method | Endpoint | 说明 |
|--------|----------|------|
| `POST` | `/api/autotf/tf-configs/<pk>/apply/` | 触发 apply（前置条件不满足时返回 400） |
| `POST` | `/api/autotf/tf-configs/<pk>/destroy/` | 销毁本地 state 中的托管资源 |

---

## 业务规则与约束

| # | 规则 |
|---|------|
| B1 | 配置创建或内容更新后可显式发起扫描 |
| B2 | 配置内容更新时 `is_scanned` 重置为 `False`，直至新一轮扫描完成 |
| B3 | 每份配置只保留最后一次扫描记录，覆盖写入 |
| B4 | `is_scanned=False` 时，apply 接口拒绝请求（400） |
| B4.1 | `is_scanned` 只要扫描产出结果（`status=done`）即置为 `True`，不依赖 findings 是否干净 |
| B5 | 用户手动扫描只能选已启用工具的子集 |
| B6 | PDF 实时生成，不落盘 |
| B7 | 普通用户只能操作自己名下的配置，管理员可跨用户管理 |
| B8 | 同一用户下配置名唯一 |
| B9 | 用户**不可修改** `ScanReport`，报告只能由扫描流程写入 |
| B10 | 删除 `ScanReport` 后，若该配置下已无任何报告，自动将 `is_scanned` 重置为 `False` |

---

## 代码结构规范

模块结构如下。

```
autotf/
├── models.py          # TerraformConfig, TerraformTool, ScanReport
├── serializers.py     # 读写分离：XxxResponseSerializer / XxxCreateSerializer / XxxUpdateSerializer
├── views.py           # JSON 接口使用 APIView，HTML / PDF 使用 Django View
├── services.py        # 配置、工具、扫描、报告及 Terraform state 服务
├── urls.py            # 路由，风格对齐 kcore/urls.py
├── admin.py           # TerraformTool 在 admin 维护
├── tests.py           # 接口参数校验 + 权限校验（不能访问他人资源）
└── migrations/
```

### View 层规范

- 配置相关接口通过 `check_owner` 检查归属，工具写接口检查 `is_staff`。
- View 只做调度，不写业务逻辑
- 统一使用 `ResponseMixin` 的 `success_response` / `error_response`
- 全部 REST，无 WebSocket

### Serializer 命名规范

| 场景 | 命名示例 |
|------|---------|
| 输出（列表） | `TerraformConfigListSerializer` |
| 输出（详情） | `TerraformConfigDetailSerializer` |
| 输入（创建） | `TerraformConfigCreateSerializer` |
| 输入（更新） | `TerraformConfigUpdateSerializer` |