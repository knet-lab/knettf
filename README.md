# knettf

**NetSentinel** 网络入侵检测平台，以及配套的 Kubernetes 流量实验环境（lab）。线上地址：https://knettf.com

实验集群用 Cilium/Hubble（eBPF）观测网络流量，经各节点的 flow-shipper 过滤、去重后写入 Kafka。NetSentinel 后端把事件聚合成双向流。线上已启用采集模式，将特征写入 `vigil_collectrecord`。检测模式默认使用 `LofBaselineModel`（`lof_baseline_v1`），结果写入检测记录并在前端展示。

本仓库由原 `NetSentinel`（平台）和 `knetsentinel`（实验环境）两个仓库合并而来，保留了两边的提交历史。

**新人入口**：先读 [docs/soar009/LAYOUT.md](docs/soar009/LAYOUT.md)（目录结构，哪些东西不在仓库里），再读 [docs/soar009/ONBOARDING.md](docs/soar009/ONBOARDING.md)（数据流程和日常操作）。数据脚本统一用 `.venv/bin/python scripts/manage.py --help` 查看。

```mermaid
flowchart LR
    subgraph LAB["lab/ · 实验集群（5 台 KVM VM）"]
        direction TB
        TR["正常流量<br/>Online Boutique + 客户端区"]
        CIL["Cilium / Hubble"]
        KAF[("Kafka<br/>ebpf-net-logs")]
        TR --> CIL -- "flow-shipper" --> KAF
    end
    BE["apps/backend<br/>Django · vigil / kcore / autotf"]
    FE["apps/frontend<br/>Vue · 站内手册 /help"]
    KAF -- "vigil/ingest/bridge.py" --> BE
    FE -- "REST / WebSocket" --> BE
```

---

> **交接与迁移**：见 [docs/soar009/HANDOVER.md](docs/soar009/HANDOVER.md)（现状、和当前环境绑定的值、迁移步骤、离开前检查清单）。数据规范（过滤、切流、35 个特征、标签）见 [docs/soar009/data-spec-v1.md](docs/soar009/data-spec-v1.md)。离线实验结论：特征与窗口见 [docs/soar009/feature-experiments-2026-11.md](docs/soar009/feature-experiments-2026-11.md)，模型性能对比见 [docs/soar009/model-comparison-2026-11.html](docs/soar009/model-comparison-2026-11.html)。模型方接入见 [model-kit/](model-kit/README.md)。

---

## 目录结构

| 目录 | 内容 |
|------|------|
| `apps/backend/` | Django 后端。`vigil`：检测（Kafka 消费、模型、检测记录 API）；`kcore`：用户与集群管理；`autotf`：Terraform 配置扫描；`common`：公共工具 |
| `apps/frontend/` | Vue 3 + Vite 前端，包含站内使用手册（`src/views/help/`，访问 `/help`） |
| `lab/` | 实验环境：集群部署、Kafka / flow-shipper 清单、正常流量仿真与采集管道。见 [lab/README.md](lab/README.md) |
| `model-kit/` | 模型接入规范、模板、样本数据（给模型方用），见 [model-kit/README.md](model-kit/README.md) |
| `scripts/` | 数据脚本，入口 `scripts/manage.py`（同步、快照、还原、导出） |
| `ops/` | 运维：`deploy/`（systemd、cron、sudoers、cloudflared 配置）、`scripts/deploy.sh`（部署）、`scripts/auto-deploy.sh`（自动部署）、`scripts/check.sh`（检查） |
| `.github/workflows/` | PR 自动检查（GitHub Actions） |
| `docs/soar009/` | 项目文档：交接（`HANDOVER.md`）、目录说明（`LAYOUT.md`）、新人手册（`ONBOARDING.md`）、数据规范（`data-spec-v1.md`）、离线实验结论；`structure/` 架构文档与图；`archive/` 旧资料（含已停用的集群内检测器 `detector/`） |
| `experiments/` | 离线实验脚本、数据和结果，**不进 Git**（只在维护机本地），见 [docs/soar009/LAYOUT.md](docs/soar009/LAYOUT.md) |

Python 环境有两套，都用 [uv](https://docs.astral.sh/uv/) 管理：根目录的 `pyproject.toml` 是后端的，`lab/pyproject.toml` 是实验脚本的。

---

## 一句话流程

> 在自己的开发目录改代码 → `git push` → GitHub 网页开 PR → 自动检查通过后合并 → 服务器定时检查并自动部署。

```mermaid
flowchart LR
    DEV["~/github/knettf<br/>开发空间"] -- "git push" --> PR["GitHub PR<br/>自动检查 check"]
    PR -- "Merge" --> MAIN[("GitHub main")]
    MAIN -- "定时器 · 每 2 分钟" --> PROD["/srv/netsentinel/prod<br/>knettf.com"]
    MAIN -- "定时器 · 每 2 分钟" --> LABD["/srv/netsentinel/lab<br/>实验环境"]
```

---

## 日常开发（每次都这样做）

```bash
cd ~/github/knettf
git switch dev/<名字>             # 自己的长期分支（第一次：git switch -c dev/<名字> origin/main && git push -u origin dev/<名字>）
git pull --ff-only origin main   # 开工前同步 main（上次合并后的合并提交）

# …改代码、本地调试…

git add -A && git commit -m "模块：说明"
git push
```

然后在 GitHub 网页上：

1. 点 **Compare & pull request**，确认 `base: main ← compare: dev/<名字>`，**Create pull request**。
2. 等 PR 页面上的检查 **check** 变绿（约 3 分钟）。没通过就本地修好再 `git push`，PR 会自动重新检查。PR 开着时继续 `git push` 的提交会自动加进这个 PR；合并只包含点击合并那一刻已有的提交，之后推的需要另开 PR。
3. 合并按钮选 **Create a merge commit**（不要选 Squash / Rebase）→ **Merge pull request** → **Confirm merge**。
4. **不要点 Delete branch**，个人分支下次接着用。

合并后把个人分支同步到 `main`，让两边提交号一致（GitHub 合并会在 `main` 上多出一个合并提交）：

```bash
git pull --ff-only origin main && git push
```

上线是自动的，看进度：`tail -f /srv/netsentinel/logs/auto-deploy.log`

规则（GitHub 分支保护强制执行）：`main` 只能通过 PR 合入，检查不通过不能合并，禁止直接 push / force push。

---

## 本地开发环境

### 第一次准备

```bash
git clone git@github.com:knet-lab/knettf.git ~/github/knettf    # 使用有仓库访问权限的 GitHub SSH 密钥
cd ~/github/knettf
git config user.name  "<GitHub 用户名>"
git config user.email "<GitHub 上已验证的邮箱>"
```

创建本地配置文件，从开发凭据填写数据库连接。

| 文件 | 内容 |
|------|------|
| `apps/backend/backend/.env` | 从开发凭据配置 `VIGIL_DB_*`，确认指向 `127.0.0.1:5433/vigil_dev`，并设置 `VIGIL_KAFKA_GROUP_ID=vigil-bridge-dev` |
| `apps/frontend/.env` | `VITE_API_BASE=/api`、`VITE_WS_BASE=` |

### 启动

```bash
uv sync                                                   # 在仓库根目录生成 .venv
cd apps/backend
../../.venv/bin/python manage.py migrate
../../.venv/bin/python manage.py migrate --database=vigil
../../.venv/bin/python manage.py runserver 8090          # 后端 :8090

# 另开终端，从仓库根目录执行
cd apps/frontend
pnpm install --frozen-lockfile
pnpm dev                                                  # 前端 :5173，/api、/ws 代理到 :8090
```

### 开发和线上怎么隔开

| | 开发 | 线上 |
|---|---|---|
| 代码目录 | `~/github/knettf` | `/srv/netsentinel/prod` |
| 端口 | 8090 / 5173 | 8080（经 Cloudflare 隧道到 knettf.com） |
| `vigil` 库 | `pg-dev` 的 `vigil_dev`（5433） | `pg` 的 `vigil`（5432） |
| Kafka 消费组 | `vigil-bridge-dev` | 线上的组 |

### 本地检查（可选）

PR 上的自动检查跑的就是这个脚本，本地先跑能更早发现问题：

```bash
ops/scripts/check.sh                 # 全部：backend / frontend / lab / ops
ops/scripts/check.sh frontend        # 只查一部分
```

后端：依赖、`manage.py check`、漏生成的迁移、Django 测试；前端：`pnpm build`（含类型检查）；lab：Python / Shell 语法；ops：Shell 语法。不连 Kafka、不改线上数据。

此外还有两项检查，CI 不跑，只在本地运行：

```bash
.venv/bin/ruff check apps/backend lab model-kit ops    # Python lint（规则在 pyproject.toml）
(cd apps/frontend && npx eslint . && npx oxlint . --deny-warnings)

# 集群只读检查：用当前代码处理集群 Kafka 里最近的真实流量，约 5 秒
cd apps/backend && VIGIL_KAFKA_GROUP_ID=vigil-bridge-dev ../../.venv/bin/python manage.py cluster_check
```

`cluster_check` 检查节点、flow-shipper、Kafka 是否就绪、最近有没有新消息，再用当前分支的拼流代码和 `VIGIL_MODELS` 里的模型处理最近的消息，确认 35 个特征齐全、取值合理（时间单位是微秒），模型输出合法。只读：不写库、不提交 Kafka 偏移量、不发包。退出码 0 通过，1 失败，2 集群不可达。

建议在自己的检出里装一个推送前钩子（`.git/hooks/pre-push`，不进仓库），依次运行以上全部检查，集群不可达时只提示不拦截，紧急时用 `git push --no-verify` 跳过。

---

## 自动部署做了什么

`netsentinel-autodeploy.timer` 每 2 分钟以 `netsentinel` 账户运行 `ops/scripts/auto-deploy.sh`：

1. GitHub `main` 有新提交，且检查已通过 → 开始部署；
2. 按改动路径：
   - `apps/backend/`、`pyproject.toml`、`uv.lock` → `deploy.sh -backend`（`uv sync`、`check`、`collectstatic`、`migrate` default 库）
   - `apps/frontend/` → `deploy.sh -frontend`（`pnpm build`）
   - 其他文件 → `deploy.sh -none`（只拉代码）
   - `lab/` → `sync-to-srv.sh`（更新实验环境）
3. 平台部署时重启 `netsentinel` 并确认 HTTP 200。仅改动 `lab/` 时，平台更新检出，服务继续运行。

平台部署失败会记录失败提交和日志，修复后合入新 PR 会再次部署。实验环境同步失败会在下一轮重试。

**仍需手动的两件事：**

- `vigil` 库（PostgreSQL）有新迁移时（日志会提示）：
  `cd /srv/netsentinel/prod/apps/backend && ../../.venv/bin/python manage.py migrate --database=vigil`
- 改了 `ops/deploy/` 下的 systemd / cron / sudoers 文件：需 sudo 复制到 `/etc/` 对应位置（systemd 还要 `sudo systemctl daemon-reload`）。

**回退**：在自己分支上 `git revert <提交>` → PR → 合并，自动部署回旧代码。

---

## 检测模型（更换与上线）

模型代码、成品和默认模型配置通过 Git 发布。线上 Kafka 流量进入检测链路还需要启用检测模式，见[新人手册](docs/soar009/ONBOARDING.md#55-切换采集检测模式需要线上权限)。完整步骤见网站手册 **更换检测模型**（`/help/model`，源文件 `apps/frontend/src/views/help/pages/model.vue`）和 [model-kit/README.md](model-kit/README.md)。

| 什么 | 放在哪 |
|---|---|
| 推理代码 | `apps/backend/vigil/detection/<模型名>/model.py`（+ `__init__.py`），每个模型一个目录，目录名 = 模型名 |
| 训练好的模型文件 | `apps/backend/vigil/detection/<模型名>/files/`，随代码进 Git |
| 启用哪些模型 | `apps/backend/backend/settings.py` 的 `VIGIL_MODELS` 默认值（线上 `.env` 不要写 `VIGIL_MODELS`） |
| 训练代码、训练数据 | **不进 Git**，由模型方在自己的环境里训练 |

拿到一个训练好的 `.joblib`：

1. **同一个模型的新版本**（算法、特征、预处理不变）：覆盖 `detection/<模型名>/files/` 下的同名文件。
2. **新模型**：新建 `detection/<模型名>/`，从 `model-kit/my_model.py` 写 `model.py`（按训练时的特征和预处理调用模型，返回 `DetectionResult`），再把类加进 `VIGIL_MODELS`。
3. 检查：`cd apps/backend && ../../.venv/bin/python manage.py check_model`，并用 `model-kit/try_my_model.py` 在正常数据上看误报率和**每条耗时**。
4. 任务分支 → PR → CI（`test_models` 会加载并检查每个启用的模型）→ 合并 → 自动部署并重启。回滚：revert 这个 PR。

**资源消耗很重要。** 平台逐条调用 `predict`，模型慢会让流积压、后端 CPU 长期占满，并扰动实验集群采到的时间特征。2026-11-17 把 `ads_ml_ocsvm` 换成 `lof_baseline_v1` 的实测：

| | ads_ml_ocsvm | lof_baseline_v1 |
|---|---|---|
| 单条流推理（逐条、单线程） | 154 ms | 1.9 ms |
| 后端服务平均 CPU | 约 86% | 约 42%（含 Kafka、切流、写库） |
| 后端内存 | 峰值 276 MB | 约 270 MB（不随流量增长，上限 3 GB） |

上线新模型前必须看每条耗时，建议不超过几毫秒；同时启用多个模型时耗时和写库量按个数叠加。

## 运维速查

| 要做的事 | 命令 |
|----------|------|
| 线上当前版本 | `git -C /srv/netsentinel/prod log --oneline -1` |
| 自动部署日志 | `tail -f /srv/netsentinel/logs/auto-deploy.log` |
| 定时器下次运行 | `systemctl list-timers netsentinel-autodeploy.timer` |
| 立即触发一次部署 | `sudo systemctl start netsentinel-autodeploy.service` |
| 平台状态 / 日志 | `sudo systemctl status netsentinel` ／ `sudo journalctl -u netsentinel -n 200 -f` |
| 重启平台 | `sudo systemctl restart netsentinel` |
| knettf.com 打不开 | `sudo systemctl status cloudflared-knettf`（隧道），必要时 `restart` |
| 手动部署平台 | `/srv/netsentinel/prod/ops/scripts/deploy.sh -backend`（或 `-frontend` / `-all` / `-none`） |
| 手动更新实验环境 | `bash /srv/netsentinel/lab/sync-to-srv.sh`（`-n` 预览） |

`sudo` 这几条免密码，前提是账户在 `netsentinel` 组里（`id` 查看）。每天 0 点 cron 滚动 `vigil` 分区（`rotate_partitions`）。

**服务器目录**

| 路径 | 内容 |
|------|------|
| `/srv/netsentinel/prod` | 线上平台代码（只由部署脚本更新，**不要在里面改代码**） |
| `/srv/netsentinel/lab` → `lab-repo/lab` | 实验环境检出，由部署脚本更新；采集快照与导出见新人手册 |
| `/srv/netsentinel/legacy/models/` | 旧的模型文件目录（模型文件已随代码进 Git，不再使用） |
| `/srv/netsentinel/logs/` | 自动部署、分区滚动的日志 |
| `/srv/netsentinel/tools/` | 部署用的 uv、node，以及 checkov |
| `/srv/netsentinel/backups/` | 备份 |

---

## 不进仓库的内容

运行日志、`.env`、本地数据库和依赖构建产物由 Git 忽略规则管理。采集快照和导出数据放在 `~/knettf-data/`。提交前检查暂存内容，避免提交凭据和本地数据。版本化的模型成品和示例 CSV 位于各自模块。

## 更多文档

- 站内手册 `/help`（中英文）：服务器环境、后端 / 前端 / 数据库 / 检测模型、实验环境、备份与关机、故障排查
- [lab/README.md](lab/README.md)：实验集群搭建、网络规划、发包与采集脚本
- `docs/soar009/structure/`：架构设计、数据库结构、模块图
