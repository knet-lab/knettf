from django.db import migrations

OLD_CMD = 'tflint --format json {target_dir}'
NEW_CMD = 'tflint --format json --chdir {target_dir}'


def forwards(apps, schema_editor):
    # tflint v0.47 起不再接受位置参数目录，旧命令每次都报错、结果为空。
    # 只改仍是旧默认命令的记录，管理员手动改过的不动。
    TerraformTool = apps.get_model('autotf', 'TerraformTool')
    TerraformTool.objects.filter(name='tflint', cmd=OLD_CMD).update(cmd=NEW_CMD)


def backwards(apps, schema_editor):
    TerraformTool = apps.get_model('autotf', 'TerraformTool')
    TerraformTool.objects.filter(name='tflint', cmd=NEW_CMD).update(cmd=OLD_CMD)


class Migration(migrations.Migration):

    dependencies = [
        ('autotf', '0006_restore_owner_fk_constraint'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
