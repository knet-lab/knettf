"""checkov 规则的严重级别表（写入 checkov 工具的 severity_map）。

开源版 checkov 不提供严重级别：SARIF 输出里每条结果都是 level=error，JSON 输出的
severity 为 None（级别只有接入 Prisma Cloud 才有）。直接按 SARIF level 映射会让
所有 checkov 结果都成为 HIGH，几乎任何配置都无法 apply。

因此这里维护一份"确实应阻止 apply"的规则清单，其余规则一律为 MEDIUM（只展示，
不阻止 apply）。上线后管理员可在「TF Tools」页面直接编辑 checkov 的 severity_map
调整，无需改代码；这里的清单只在 autotf_init 和首次迁移时作为默认值写入。

选取原则：容器逃逸 / 宿主机访问、权限过大、对公网开放管理端口或数据、硬编码凭据。
"""

CHECKOV_HIGH_RULES = [
    # ── Kubernetes：特权与宿主机访问 ──
    'CKV_K8S_1',    # 共享宿主机 PID 命名空间（PSP）
    'CKV_K8S_2',    # 特权容器（PSP）
    'CKV_K8S_3',    # 共享宿主机 IPC 命名空间（PSP）
    'CKV_K8S_4',    # 共享宿主机网络命名空间（PSP）
    'CKV_K8S_5',    # allowPrivilegeEscalation（PSP）
    'CKV_K8S_16',   # 特权容器
    'CKV_K8S_17',   # 共享宿主机 PID 命名空间
    'CKV_K8S_18',   # 共享宿主机 IPC 命名空间
    'CKV_K8S_19',   # 共享宿主机网络命名空间
    'CKV_K8S_20',   # allowPrivilegeEscalation
    'CKV_K8S_27',   # 挂载 docker daemon socket
    'CKV_K8S_39',   # CAP_SYS_ADMIN
    'CKV_K8S_49',   # Role / ClusterRole 使用通配符
    'CKV_K8S_159',  # 特权容器
    # ── 云资源：对公网开放 / 权限过大 / 硬编码凭据 ──
    'CKV_AWS_1',    # IAM 策略允许 *:* 管理员权限
    'CKV_AWS_62',   # IAM 策略允许 *:* 管理员权限
    'CKV_AWS_20',   # S3 ACL 公开读
    'CKV_AWS_57',   # S3 ACL 公开写
    'CKV_AWS_24',   # 安全组 0.0.0.0/0 开放 22
    'CKV_AWS_25',   # 安全组 0.0.0.0/0 开放 3389
    'CKV_AWS_277',  # 安全组 0.0.0.0/0 开放全部端口
    'CKV_AWS_41',   # provider 中硬编码 AWS 密钥
    'CKV_AZURE_9',  # RDP 对公网开放
    'CKV_AZURE_10', # SSH 对公网开放
    'CKV_AZURE_11', # SQL 数据库对 0.0.0.0/0 开放
    'CKV_GCP_2',    # 防火墙对公网开放 SSH
    'CKV_GCP_3',    # 防火墙对公网开放 RDP
    'CKV_GCP_11',   # Cloud SQL 对公网开放
    # ── 硬编码凭据（secrets 扫描；不含误报较多的高熵字符串 CKV_SECRET_6 / 19）──
    'CKV_SECRET_1', 'CKV_SECRET_2', 'CKV_SECRET_3', 'CKV_SECRET_4', 'CKV_SECRET_5',
    'CKV_SECRET_7', 'CKV_SECRET_8', 'CKV_SECRET_9', 'CKV_SECRET_11', 'CKV_SECRET_12',
    'CKV_SECRET_13', 'CKV_SECRET_14', 'CKV_SECRET_15', 'CKV_SECRET_16', 'CKV_SECRET_17',
    'CKV_SECRET_18',
]

# '*' 是未列出规则的默认级别
CHECKOV_SEVERITY_MAP = {'*': 'MEDIUM', **{rule: 'HIGH' for rule in CHECKOV_HIGH_RULES}}
