import shutil
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from autotf.models import ScanReport, TerraformConfig, TerraformTool
from autotf.services import TerraformStateService


class Command(BaseCommand):
    help = 'Clear all autotf data: ScanReport, TerraformConfig, TerraformTool, uploaded files and terraform state'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force', action='store_true',
            help='Clear even if some configs still manage resources (their state is lost)')

    def handle(self, *args, **options):
        # 清掉 state 后，已部署的资源就无法再通过 autotf 管理或 destroy
        managing = [
            (c.pk, c.name, n) for c in TerraformConfig.objects.all()
            if (n := TerraformStateService.managed_resource_count(c))
        ]
        if managing and not options['force']:
            for pk, name, n in managing:
                self.stderr.write(f'  config {pk} "{name}": {n} managed resource(s)')
            raise CommandError(
                'Some configs still manage resources. Destroy them first, or pass --force.')

        report_count = ScanReport.objects.count()
        config_count = TerraformConfig.objects.count()
        tool_count = TerraformTool.objects.count()

        ScanReport.objects.all().delete()
        TerraformConfig.objects.all().delete()
        TerraformTool.objects.all().delete()

        terraform_dir = settings.BASE_DIR / 'terraform'
        if terraform_dir.exists():
            shutil.rmtree(terraform_dir)
            self.stdout.write(f'Deleted directory: {terraform_dir}')

        state_dir = Path(settings.AUTOTF_STATE_DIR)
        if state_dir.exists():
            shutil.rmtree(state_dir)
            self.stdout.write(f'Deleted directory: {state_dir}')

        self.stdout.write(self.style.SUCCESS(
            f'Cleared: {report_count} reports, {config_count} configs, {tool_count} tools'
        ))
