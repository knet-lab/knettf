from typing import TYPE_CHECKING

from django.db import models


class TerraformConfig(models.Model):
    if TYPE_CHECKING:
        # Django 运行时自动生成的属性，类型检查器看不到，这里声明一下（不影响模型和迁移）
        owner_id: int                    # 外键 owner 的主键
        scan_report: 'ScanReport'        # ScanReport.config 的反向一对一（不存在时抛 DoesNotExist）

    APPLY_SUCCESS = 'success'
    APPLY_FAILED  = 'failed'
    APPLY_STATUS_CHOICES = [
        (APPLY_SUCCESS, 'Success'),
        (APPLY_FAILED,  'Failed'),
    ]

    id = models.AutoField(primary_key=True)
    owner = models.ForeignKey(
        'kcore.User', on_delete=models.CASCADE, related_name='terraform_configs')
    name = models.CharField(max_length=255)
    file = models.FileField(upload_to='terraform/')
    is_scanned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    ACTION_APPLY   = 'apply'
    ACTION_DESTROY = 'destroy'
    ACTION_CHOICES = [
        (ACTION_APPLY,   'Apply'),
        (ACTION_DESTROY, 'Destroy'),
    ]

    # Apply / destroy tracking（last_apply_* 记录最近一次 apply 或 destroy）
    last_apply_action = models.CharField(
        max_length=10, choices=ACTION_CHOICES, null=True, blank=True)
    last_apply_at     = models.DateTimeField(null=True, blank=True)
    last_apply_status = models.CharField(
        max_length=10, choices=APPLY_STATUS_CHOICES, null=True, blank=True)
    last_apply_output = models.TextField(blank=True, default='')

    class Meta:
        unique_together = [['owner', 'name']]


class TerraformTool(models.Model):
    OUTPUT_JSON  = 'json'
    OUTPUT_SARIF = 'sarif'
    OUTPUT_FORMAT_CHOICES = [
        (OUTPUT_JSON,  'JSON'),
        (OUTPUT_SARIF, 'SARIF'),
    ]

    id         = models.AutoField(primary_key=True)
    name       = models.CharField(max_length=255, unique=True)
    version    = models.CharField(max_length=50)
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Execution
    cmd      = models.CharField(max_length=500, default='')
    init_cmd = models.CharField(max_length=500, blank=True, default='')

    # Output
    output_format = models.CharField(
        max_length=10, choices=OUTPUT_FORMAT_CHOICES, default=OUTPUT_JSON)

    # JSON field mapping (only used when output_format == 'json')
    items_path          = models.CharField(max_length=255, blank=True, default='')
    severity_field      = models.CharField(max_length=100, blank=True, default='')
    severity_map        = models.JSONField(default=dict, blank=True)
    rule_id_field       = models.CharField(max_length=100, blank=True, default='')
    description_field   = models.CharField(max_length=100, blank=True, default='')
    location_file_field = models.CharField(max_length=100, blank=True, default='')
    location_line_field = models.CharField(max_length=100, blank=True, default='')


class ScanReport(models.Model):
    PENDING = 'pending'
    RUNNING = 'running'
    DONE = 'done'
    FAILED = 'failed'
    STATUS_CHOICES = [
        (PENDING, 'Pending'),
        (RUNNING, 'Running'),
        (DONE, 'Done'),
        (FAILED, 'Failed'),
    ]

    id = models.AutoField(primary_key=True)
    config = models.OneToOneField(
        TerraformConfig, on_delete=models.CASCADE, related_name='scan_report')
    tools = models.ManyToManyField(TerraformTool)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    result = models.JSONField(default=dict)
    scanned_at = models.DateTimeField(null=True, blank=True)
