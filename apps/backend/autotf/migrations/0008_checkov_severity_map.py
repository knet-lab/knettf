from django.db import migrations

# 写入时的默认清单（与当时的 autotf/checkov_severity.py 一致）。这里写成字面量，
# 之后修改那个文件不会改变本迁移的行为。
CHECKOV_SEVERITY_MAP = {'*': 'MEDIUM',
 'CKV_K8S_1': 'HIGH',
 'CKV_K8S_2': 'HIGH',
 'CKV_K8S_3': 'HIGH',
 'CKV_K8S_4': 'HIGH',
 'CKV_K8S_5': 'HIGH',
 'CKV_K8S_16': 'HIGH',
 'CKV_K8S_17': 'HIGH',
 'CKV_K8S_18': 'HIGH',
 'CKV_K8S_19': 'HIGH',
 'CKV_K8S_20': 'HIGH',
 'CKV_K8S_27': 'HIGH',
 'CKV_K8S_39': 'HIGH',
 'CKV_K8S_49': 'HIGH',
 'CKV_K8S_159': 'HIGH',
 'CKV_AWS_1': 'HIGH',
 'CKV_AWS_62': 'HIGH',
 'CKV_AWS_20': 'HIGH',
 'CKV_AWS_57': 'HIGH',
 'CKV_AWS_24': 'HIGH',
 'CKV_AWS_25': 'HIGH',
 'CKV_AWS_277': 'HIGH',
 'CKV_AWS_41': 'HIGH',
 'CKV_AZURE_9': 'HIGH',
 'CKV_AZURE_10': 'HIGH',
 'CKV_AZURE_11': 'HIGH',
 'CKV_GCP_2': 'HIGH',
 'CKV_GCP_3': 'HIGH',
 'CKV_GCP_11': 'HIGH',
 'CKV_SECRET_1': 'HIGH',
 'CKV_SECRET_2': 'HIGH',
 'CKV_SECRET_3': 'HIGH',
 'CKV_SECRET_4': 'HIGH',
 'CKV_SECRET_5': 'HIGH',
 'CKV_SECRET_7': 'HIGH',
 'CKV_SECRET_8': 'HIGH',
 'CKV_SECRET_9': 'HIGH',
 'CKV_SECRET_11': 'HIGH',
 'CKV_SECRET_12': 'HIGH',
 'CKV_SECRET_13': 'HIGH',
 'CKV_SECRET_14': 'HIGH',
 'CKV_SECRET_15': 'HIGH',
 'CKV_SECRET_16': 'HIGH',
 'CKV_SECRET_17': 'HIGH',
 'CKV_SECRET_18': 'HIGH'}


def forwards(apps, schema_editor):
    # 开源版 checkov 所有结果都是 level=error，原先全部计为 HIGH。
    # 只给还没配置过 severity_map 的 checkov 记录写入默认清单，管理员改过的不动。
    TerraformTool = apps.get_model('autotf', 'TerraformTool')
    for tool in TerraformTool.objects.filter(name='checkov'):
        if not tool.severity_map:
            tool.severity_map = CHECKOV_SEVERITY_MAP
            tool.save(update_fields=['severity_map'])


def backwards(apps, schema_editor):
    TerraformTool = apps.get_model('autotf', 'TerraformTool')
    for tool in TerraformTool.objects.filter(name='checkov'):
        if tool.severity_map == CHECKOV_SEVERITY_MAP:
            tool.severity_map = {}
            tool.save(update_fields=['severity_map'])


class Migration(migrations.Migration):

    dependencies = [
        ('autotf', '0007_fix_tflint_cmd'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
