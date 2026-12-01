import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db.models import Q, QuerySet
from django.core.files.base import ContentFile
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from .models import ScanReport, TerraformConfig, TerraformTool

logger = logging.getLogger(__name__)

# 扫描工具超时（秒）。init 可能要下载 provider，给得宽一些
SCAN_INIT_TIMEOUT = 180
SCAN_TOOL_TIMEOUT = 300
APPLY_INIT_TIMEOUT = 180
APPLY_TIMEOUT = 600

# 手动扫描也必须包含的工具：安全扫描器对语法错误的配置可能报 0 条
REQUIRED_SCAN_TOOL = 'terraform_validate'


class TerraformConfigService:
    @staticmethod
    def get_config_by_id(config_id: int) -> TerraformConfig:
        try:
            return TerraformConfig.objects.get(id=config_id)
        except TerraformConfig.DoesNotExist:
            raise NotFound('Config not found')

    @staticmethod
    def get_configs_by_user(user) -> QuerySet[TerraformConfig]:
        return TerraformConfig.objects.filter(owner=user)

    @staticmethod
    def create_from_file(owner, name: str, file) -> TerraformConfig:
        config = TerraformConfig(owner=owner, name=name, file=file)
        config.save()
        return config

    @staticmethod
    def create_from_text(owner, name: str, content: str) -> TerraformConfig:
        config = TerraformConfig(owner=owner, name=name)
        filename = f'{name}.tf'
        config.file.save(filename, ContentFile(content.encode()), save=True)
        return config

    @staticmethod
    def read_content(config: TerraformConfig) -> str:
        config.file.open('rb')
        content = config.file.read().decode('utf-8')
        config.file.close()
        return content

    @staticmethod
    def update_config(config: TerraformConfig, **kwargs) -> TerraformConfig:
        if 'name' in kwargs:
            config.name = kwargs['name']
        if 'file' in kwargs:
            config.file.delete(save=False)
            config.file = kwargs['file']
            config.is_scanned = False
        elif 'content' in kwargs:
            config.file.delete(save=False)
            filename = f'{config.name}.tf'
            config.file.save(filename, ContentFile(
                kwargs['content'].encode()), save=False)
            config.is_scanned = False
        elif 'name' in kwargs:
            # name-only: rename stored file to stay in sync; content unchanged, scan remains valid
            _, ext = os.path.splitext(config.file.name)
            new_filename = f'{config.name}{ext}'
            config.file.open('rb')
            file_content = config.file.read()
            config.file.close()
            config.file.delete(save=False)
            config.file.save(new_filename, ContentFile(
                file_content), save=False)
        config.save()
        return config

    @staticmethod
    def delete_config(config: TerraformConfig):
        # state 里还有资源时删除配置，这些资源就再也没法通过 autotf 管理了
        count = TerraformStateService.managed_resource_count(config)
        if count:
            raise ValidationError(
                f'Config still manages {count} resource(s). Run destroy before deleting it.')
        config.file.delete(save=False)
        TerraformStateService.remove(config)
        config.delete()


class TerraformToolService:
    @staticmethod
    def get_all_tools():
        return TerraformTool.objects.all()

    @staticmethod
    def get_enabled_tools():
        return TerraformTool.objects.filter(is_enabled=True)

    @staticmethod
    def get_tools_by_ids(tool_ids: list):
        return TerraformTool.objects.filter(id__in=tool_ids, is_enabled=True)

    @staticmethod
    def get_tool_by_id(tool_id: int) -> TerraformTool:
        try:
            return TerraformTool.objects.get(id=tool_id)
        except TerraformTool.DoesNotExist:
            raise NotFound('Tool not found')

    @staticmethod
    def create_tool(**kwargs) -> TerraformTool:
        tool = TerraformTool(**kwargs)
        tool.save()
        return tool

    @staticmethod
    def update_tool(tool: TerraformTool, **kwargs) -> TerraformTool:
        for key, value in kwargs.items():
            setattr(tool, key, value)
        tool.save()
        return tool

    @staticmethod
    def delete_tool(tool: TerraformTool):
        tool.delete()


class ScanReportService:
    @staticmethod
    def _get_report(config: TerraformConfig) -> ScanReport:
        try:
            return config.scan_report
        except ScanReport.DoesNotExist:
            raise NotFound('No scan report for this config')

    @staticmethod
    def get_report_by_config(config: TerraformConfig) -> ScanReport:
        return ScanReportService._get_report(config)

    @staticmethod
    def delete_report(config: TerraformConfig):
        ScanReportService._get_report(config).delete()
        config.is_scanned = False
        config.save(update_fields=['is_scanned'])


class TerraformStateService:
    """每份配置一个持久工作目录（AUTOTF_STATE_DIR/<config_id>/），保存 state。

    原先 apply 在临时目录中执行，state 随目录删除：无法重复 apply、改配置后旧资源不会
    更新或删除、也无法 destroy。
    """

    @staticmethod
    def workdir(config: TerraformConfig) -> Path:
        return Path(settings.AUTOTF_STATE_DIR) / str(config.pk)

    @staticmethod
    def managed_resource_count(config: TerraformConfig) -> int:
        """本地 state 中仍在管理的资源实例数（data source 不计）。

        配置若声明了远程 backend，本地没有 state 文件，这里返回 0。
        """
        state_file = TerraformStateService.workdir(config) / 'terraform.tfstate'
        try:
            data = json.loads(state_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return 0
        return sum(
            len(r.get('instances') or [])
            for r in data.get('resources') or []
            if r.get('mode') == 'managed'
        )

    @staticmethod
    def remove(config: TerraformConfig):
        shutil.rmtree(TerraformStateService.workdir(config), ignore_errors=True)


class ApplyService:
    @staticmethod
    def apply(config: TerraformConfig):
        # ── Prerequisite checks ──────────────────────────────────────────
        try:
            report = config.scan_report
        except ScanReport.DoesNotExist:
            raise ValidationError('No scan report found. Run a scan first.')

        if report.status != ScanReport.DONE:
            raise ValidationError('Scan is not complete.')

        # 扫描后内容又改过：报告对应的是旧内容，必须重新扫描
        if not config.is_scanned:
            raise ValidationError('Config changed since last scan. Run a scan again.')

        # 安全扫描器对语法错误的配置可能报 0 条，必须包含语法检查
        if (TerraformTool.objects.filter(name=REQUIRED_SCAN_TOOL, is_enabled=True).exists()
                and not report.tools.filter(name=REQUIRED_SCAN_TOOL).exists()):
            raise ValidationError(f'Scan did not include {REQUIRED_SCAN_TOOL}. Run a scan again.')

        if report.result.get('summary', {}).get('high', 0) > 0:
            raise ValidationError('Cannot apply: HIGH severity issues found in scan report.')

        return ApplyService._run(config, TerraformConfig.ACTION_APPLY)

    @staticmethod
    def destroy(config: TerraformConfig):
        # destroy 只删除 state 中已有的资源，不需要扫描前置条件
        if TerraformStateService.managed_resource_count(config) == 0:
            raise ValidationError('Nothing to destroy: no managed resources in state.')
        return ApplyService._run(config, TerraformConfig.ACTION_DESTROY)

    @staticmethod
    def _run(config: TerraformConfig, action: str):
        """在配置的持久工作目录中执行 terraform init + apply/destroy。"""
        tf_bin = settings.TF_BIN
        status = TerraformConfig.APPLY_FAILED
        output = ''

        try:
            workdir = TerraformStateService.workdir(config)
            workdir.mkdir(parents=True, exist_ok=True, mode=0o700)  # state 可能含敏感信息

            config.file.open('rb')
            (workdir / 'main.tf').write_bytes(config.file.read())
            config.file.close()

            init_proc = subprocess.run(
                [tf_bin, 'init', '-input=false'],
                capture_output=True, text=True, cwd=workdir, timeout=APPLY_INIT_TIMEOUT,
            )
            output += init_proc.stdout + init_proc.stderr

            if init_proc.returncode == 0:
                proc = subprocess.run(
                    [tf_bin, action, '-auto-approve', '-input=false'],
                    capture_output=True, text=True, cwd=workdir, timeout=APPLY_TIMEOUT,
                )
                output += proc.stdout + proc.stderr
                if proc.returncode == 0:
                    status = TerraformConfig.APPLY_SUCCESS
        except subprocess.TimeoutExpired:
            output += f'\n[Timeout: terraform {action} exceeded time limit]'
        except Exception as e:
            logger.exception('autotf %s failed for config %s', action, config.pk)
            output += f'\n[Internal error: {e}]'

        config.last_apply_action = action
        config.last_apply_status = status
        config.last_apply_output = output
        config.last_apply_at = timezone.now()
        config.save(update_fields=[
            'last_apply_action', 'last_apply_status', 'last_apply_output', 'last_apply_at'])

        return config


class ScanService:
    @staticmethod
    def run_full_scan(config: TerraformConfig):
        tools = list(TerraformTool.objects.filter(is_enabled=True))
        if not tools:
            raise NotFound('No enabled tools available')
        ScanService._execute(config, tools)

    @staticmethod
    def run_manual_scan(config: TerraformConfig, tool_ids: list):
        # 用户选的工具之外，始终加上 terraform_validate（启用时）
        tools = list(TerraformTool.objects.filter(
            Q(id__in=tool_ids) | Q(name=REQUIRED_SCAN_TOOL), is_enabled=True))
        ScanService._execute(config, tools)

    @staticmethod
    def _execute(config: TerraformConfig, tools: list):
        report, _ = ScanReport.objects.update_or_create(
            config=config,
            defaults={'status': ScanReport.PENDING, 'result': {}, 'scanned_at': None},
        )
        report.tools.set(tools)
        report.status = ScanReport.RUNNING
        report.save(update_fields=['status'])

        config.is_scanned = False
        config.save(update_fields=['is_scanned'])

        try:
            config.file.open('rb')
            content = config.file.read()
            config.file.close()

            result = {'summary': {'high': 0, 'medium': 0, 'low': 0}, 'tools': {}}
            failed_tools = []

            for tool in tools:
                # 每个工具用独立目录：checkov 会在目录里留下 results.sarif，
                # validate 的 init 会留下 .terraform/，共用目录会互相污染结果
                with tempfile.TemporaryDirectory() as tmpdir:
                    tf_path = os.path.join(tmpdir, 'main.tf')
                    with open(tf_path, 'wb') as f:
                        f.write(content)
                    tool_result = ScanService._run_tool(tool, tmpdir, tf_path)

                result['tools'][tool.name] = tool_result
                if tool_result.get('error'):
                    failed_tools.append(tool.name)
                for item in tool_result['items']:
                    sev = item['severity'].lower()
                    if sev == 'critical':
                        sev = 'high'
                    if sev in result['summary']:
                        result['summary'][sev] += 1

            report.result = result
            report.scanned_at = timezone.now()
            if failed_tools:
                # 有工具没跑成功：结果不完整，不能当作"没问题"，状态记为失败以阻止 apply
                result['failed_tools'] = failed_tools
                report.status = ScanReport.FAILED
                report.save(update_fields=['result', 'status', 'scanned_at'])
                return

            report.status = ScanReport.DONE
            report.save(update_fields=['result', 'status', 'scanned_at'])

            config.is_scanned = True
            config.save(update_fields=['is_scanned'])

        except Exception:
            logger.exception('autotf scan failed for config %s', config.pk)
            report.status = ScanReport.FAILED
            report.save(update_fields=['status'])

    @staticmethod
    def _run_tool(tool: TerraformTool, target_dir: str, target_file: str) -> dict:
        """Execute tool using its stored cmd/init_cmd, then dispatch to the right parser.

        Returns {'items': [...]} on success, or {'items': [], 'error': '...'} when the tool
        could not run or its output could not be understood.
        """
        if not tool.cmd:
            return {'items': [], 'error': 'tool has no command configured'}

        cmd = tool.cmd.format(target_dir=target_dir, target_file=target_file).split()

        env = os.environ.copy()
        env['PATH'] = settings.AUTOTF_TOOLS_BIN + ':' + env.get('PATH', '')

        # Run optional init command first (e.g. terraform init). Its failure is not
        # fatal by itself: the main command (e.g. validate) reports the consequence.
        if tool.init_cmd:
            init_cmd = tool.init_cmd.format(target_dir=target_dir, target_file=target_file).split()
            try:
                subprocess.run(
                    init_cmd, capture_output=True, text=True,
                    cwd=target_dir, env=env, timeout=SCAN_INIT_TIMEOUT,
                )
            except FileNotFoundError:
                return {'items': [], 'error': f'tool not found: {init_cmd[0]}'}
            except subprocess.TimeoutExpired:
                return {'items': [], 'error': f'init timed out after {SCAN_INIT_TIMEOUT}s'}

        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True,
                cwd=target_dir, env=env, timeout=SCAN_TOOL_TIMEOUT,
            )
        except FileNotFoundError:
            return {'items': [], 'error': f'tool not found: {cmd[0]}'}
        except subprocess.TimeoutExpired:
            return {'items': [], 'error': f'timed out after {SCAN_TOOL_TIMEOUT}s'}

        stdout = proc.stdout
        if tool.output_format == TerraformTool.OUTPUT_SARIF:
            # checkov -o sarif 把结果写到 cwd 下的 results.sarif，stdout 只有 banner 和文字报告
            sarif_file = os.path.join(target_dir, 'results.sarif')
            if os.path.isfile(sarif_file):
                with open(sarif_file, encoding='utf-8') as f:
                    stdout = f.read()
            result = ScanService._parse_sarif(stdout, tool.severity_map or {})
        else:
            result = ScanService._parse_json(stdout, tool)

        if result.get('error'):
            # 附上 stderr 末尾，方便在报告里看出工具为什么失败
            stderr_tail = proc.stderr.strip()[-500:]
            if stderr_tail:
                result['error'] += f' (exit {proc.returncode}): {stderr_tail}'
            else:
                result['error'] += f' (exit {proc.returncode})'
        return result

    # ── Parsers ───────────────────────────────────────────────────

    @staticmethod
    def _get_nested(obj: Any, path: str) -> Any:
        """Traverse dot-separated path, e.g. 'results.failed_checks' or 'range.start.line'."""
        for key in path.split('.'):
            if isinstance(obj, list):
                try:
                    obj = obj[int(key)]
                except (ValueError, IndexError):
                    return None
            elif isinstance(obj, dict):
                obj = obj.get(key)
            else:
                return None
            if obj is None:
                return None
        return obj

    @staticmethod
    def _parse_json(stdout: str, tool: TerraformTool) -> dict:
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return {'items': [], 'error': 'output is not valid JSON'}

        # tflint 等工具把运行错误放在顶层 errors 里（此时 issues 为空），不能当作"没问题"
        if isinstance(data, dict) and isinstance(data.get('errors'), list) and data['errors']:
            msgs = '; '.join(str(e.get('message', e)) if isinstance(e, dict) else str(e)
                             for e in data['errors'])
            return {'items': [], 'error': f'tool reported errors: {msgs[:500]}'}

        raw_items = ScanService._get_nested(data, tool.items_path) if tool.items_path else []
        if not isinstance(raw_items, list):
            return {'items': [], 'error': f'items_path "{tool.items_path}" not found in output'}

        sev_map: dict = tool.severity_map or {}
        items = []
        for r in raw_items:
            raw_sev = (ScanService._get_nested(r, tool.severity_field) or 'LOW') if tool.severity_field else 'LOW'
            severity = sev_map.get(str(raw_sev).lower(), sev_map.get(str(raw_sev).upper(), str(raw_sev).upper()))

            rule_id     = str(ScanService._get_nested(r, tool.rule_id_field) or '')       if tool.rule_id_field       else ''
            description = str(ScanService._get_nested(r, tool.description_field) or '')   if tool.description_field   else ''
            loc_file    = str(ScanService._get_nested(r, tool.location_file_field) or '')  if tool.location_file_field else ''
            loc_line    = str(ScanService._get_nested(r, tool.location_line_field) or '')  if tool.location_line_field else ''
            location    = f'{loc_file}:{loc_line}' if loc_file or loc_line else ''

            items.append({
                'rule_id': rule_id,
                'severity': severity,
                'description': description,
                'location': location,
            })
        return {'items': items}

    @staticmethod
    def _parse_sarif(stdout: str, severity_map: dict | None = None) -> dict:
        """Parse SARIF output.

        severity_map (optional) overrides the level-based severity per rule:
        {'<rule_id>': 'HIGH', '*': 'MEDIUM'} — exact rule id first, then '*', then SARIF level.
        Needed for tools like open-source checkov, which marks every result level=error.
        """
        severity_map = severity_map or {}
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            return {'items': [], 'error': 'output is not valid SARIF JSON'}
        if not isinstance(data, dict) or not isinstance(data.get('runs'), list):
            return {'items': [], 'error': 'SARIF output has no runs'}

        SEV_MAP = {'error': 'HIGH', 'warning': 'MEDIUM', 'note': 'LOW', 'none': 'LOW'}
        items = []
        for run in data['runs']:
            rules = {r['id']: r for r in run.get('tool', {}).get('driver', {}).get('rules', [])}
            for result in run.get('results', []):
                rule_id = result.get('ruleId', '')
                level   = result.get('level', 'warning')
                severity = (
                    severity_map.get(rule_id)
                    or severity_map.get('*')
                    or SEV_MAP.get(level, 'MEDIUM')
                ).upper()

                # description: prefer rule's shortDescription, fallback to result message
                rule_meta = rules.get(rule_id, {})
                description = (
                    rule_meta.get('shortDescription', {}).get('text')
                    or result.get('message', {}).get('text', '')
                )

                location = ''
                locs = result.get('locations', [])
                if locs:
                    pl = locs[0].get('physicalLocation', {})
                    uri  = pl.get('artifactLocation', {}).get('uri', '')
                    line = pl.get('region', {}).get('startLine', '')
                    location = f'{uri}:{line}' if uri or line else ''

                items.append({
                    'rule_id': rule_id,
                    'severity': severity,
                    'description': description,
                    'location': location,
                })
        return {'items': items}

