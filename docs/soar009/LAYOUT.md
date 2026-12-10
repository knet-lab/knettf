# 仓库结构

本文说明 knettf 仓库里每个目录是什么、谁在用、哪些东西**不在**仓库里。
新人先读本文，再读 [ONBOARDING.md](ONBOARDING.md)。

## 1. 顶层目录（会进 git 的）

| 目录 | 作用 | 主要使用者 |
|---|---|---|
| `apps/backend/` | 线上后端（Django）：采集、检测、数据库、API | 线上服务 `netsentinel.service` |
| `apps/frontend/` | 网站前端（Vue） | 线上服务 |
| `scripts/` | 数据脚本，入口 `scripts/manage.py`（同步、快照、还原、导出） | 开发机，定时任务 |
| `lab/` | 实验环境：K8s 集群脚本、流量转发（shipper）、仿真流量、注入壳子 | 实验集群 |
| `model-kit/` | 模型接入规范、模板、样本数据（给模型方用） | 模型方 |
| `ops/` | 部署脚本、systemd 单元模板、CI 检查脚本 | 部署、CI |
| `docs/soar009/` | 文档：交接、数据规范、新人手册、本文；`archive/` 是旧文档 | 所有人 |
| `.github/` | CI 工作流 | GitHub |
| `README.md` | 项目总入口 | 所有人 |
| `pyproject.toml`、`uv.lock`、`.python-version` | 根目录的 Python 依赖（后端和脚本） | 开发、CI |

## 2. 仓库根目录下**不应该有**的东西（已移出）

以下内容已于 2026-11-20 移到 `/home/{username}/knettf-local/`，不在仓库里：

| 原位置 | 现位置 | 说明 |
|---|---|---|
| `experiments/` | `/home/{username}/knettf-local/artifacts/experiments/` | 模型训练和对比脚本、数据、模型文件 |
| `claude-analysis/` | `/home/{username}/knettf-local/artifacts/claude-analysis/` | 数据集压缩包、训练好的模型 |
| `lab/collect`、`lab/dataset`、`lab/replay`、`lab/simulation` | `/home/{username}/knettf-local/removed/lab/` | 旧实验脚本，`lab/README.md` 写着已删除 |
| `.env` | `/home/{username}/knettf-local/secrets/root.env` | 含 `VIGIL_BRIDGE_TOKEN`，权限 600，没有代码读取它 |
| `.cloudflared/` | `/home/{username}/knettf-local/secrets/.cloudflared/` | 隧道脚本和 pid 文件（另一个项目的隧道用） |
| `chat.md`、`Linux Host Info.md`、`terraform/` | `/home/{username}/knettf-local/notes/` | 个人笔记、主机信息、旧的 Terraform 目录 |

> 注意：`apps/backend/terraform/` 是后端 autotf 使用的目录，不是这个 `terraform/`，两者不同。

## 3. 本地但仍在仓库目录里的东西（已被 `.gitignore` 排除）

| 路径 | 用途 | 说明 |
|---|---|---|
| `.venv/` | 根目录的 Python 环境（后端、脚本） | 不进 git |
| `experiments/` | 2026-11-20 之后新做的离线实验：模型对比、TON_IoT、模拟数据窗口实验 | 不进 git。和第 2 节移走的旧 `experiments/` 不是同一批；结论见 [feature-experiments-2026-11.md](feature-experiments-2026-11.md)、[model-comparison-2026-11.html](model-comparison-2026-11.html) |
| `lab/.venv/` | 仿真客户端的 Python 环境 | 客户端服务的启动命令引用该环境 |
| `apps/backend/backend/.env` | 后端的开发配置 | 不进 git，不要提交 |
| `apps/frontend/.env`、`lab/.env` | 前端和实验配置 | 不进 git |
| `.ruff_cache/`、`__pycache__/` | 缓存 | 可随时删除 |
| `.vscode/` | 编辑器设置（已加入 `apps/backend` 的分析路径） | 不进 git |

## 4. 数据和运行时位置（都不在仓库里）

| 内容 | 位置 | 说明 |
|---|---|---|
| 数据目录 | `/home/{username}/knettf-data/` | `snapshots/`、`increments/`、`exports/`、`restored/`，权限 700 |
| 凭据 | `/home/{username}/.config/knettf/{reader.env,dev.env,pgdev-admin.env}` | 权限 600。`reader.env` 为线上只读账号，`dev.env` 为开发库账号，`pgdev-admin.env` 为 `pg-dev` 容器的超级用户 |
| 开发数据库 | 容器 `pg-dev`，`127.0.0.1:5433`，库 `vigil_dev` | 独立实例，脚本唯一写入目标；线上库在容器 `pg`（5432） |
| 线上部署 | `/srv/netsentinel/prod/` | 从 `main` 自动部署，**不在这里改代码** |
| 线上日志 | `/srv/netsentinel/logs/auto-deploy.log` | 自动部署日志 |
| 定时任务 | `/home/{username}/.config/systemd/user/knettf-snapshot.{service,timer}` | 每小时 `scripts/manage.py collect sync` |
| 仿真客户端 | `knettf-client-01..10.service`（系统级） | 使用 `lab/.venv` 和 `lab/traffic/boutique_locust.py` |

## 5. 分支和流程

- 从自己的开发分支向 `main` 提交 PR，流程见[项目 README](../../README.md)。
- 合并到 `main` 会触发线上自动部署。
- 数据和密钥不进仓库：数据放 `/home/{username}/knettf-data`，密钥放 `/home/{username}/.config/knettf/` 或 `/home/{username}/knettf-local/secrets/`。

## 6. Python 环境

根目录的 Python 环境供后端和数据脚本使用。 `lab/` 通过自己的 `pyproject.toml`、`uv.lock` 和 `.python-version` 管理实验环境。仿真客户端服务使用 `lab/.venv`。
