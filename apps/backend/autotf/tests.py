import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from kcore.models import User
from .models import ScanReport, TerraformConfig, TerraformTool
from .services import ScanService, TerraformConfigService, TerraformStateService


TF_CONTENT = 'resource "aws_instance" "example" {\n  ami = "ami-0c55b159cbfafe1f0"\n}'


def make_tf_file(name='main.tf'):
    return SimpleUploadedFile(name, TF_CONTENT.encode(), content_type='text/plain')


def _mock_execute(config, tools):
    """Replaces ScanService._execute without running real scan tools."""
    report, _ = ScanReport.objects.update_or_create(
        config=config,
        defaults={
            'status': ScanReport.DONE,
            'result': {'summary': {'high': 0, 'medium': 0, 'low': 0}, 'tools': {}},
            'scanned_at': timezone.now(),
        },
    )
    report.tools.set(tools)
    config.is_scanned = True
    config.save(update_fields=['is_scanned'])


class BaseAutotfTest(APITestCase):
    databases = {'default'}

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self._media_override = override_settings(
            MEDIA_ROOT=self.tmp_dir, AUTOTF_STATE_DIR=os.path.join(self.tmp_dir, 'state'))
        self._media_override.enable()

        self.user = User.objects.create_user(
            username='alice', email='alice@test.com', password='pass')
        self.other = User.objects.create_user(
            username='bob', email='bob@test.com', password='pass')
        self.tool = TerraformTool.objects.create(
            name='tfsec', version='1.0.0', is_enabled=True)
        self.tool_disabled = TerraformTool.objects.create(
            name='checkov', version='3.0.0', is_enabled=False)
        self.client.force_authenticate(user=self.user)

    def tearDown(self):
        self._media_override.disable()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        super().tearDown()

    def create_config(self, name='my-config'):
        return TerraformConfigService.create_from_text(
            owner=self.user, name=name, content=TF_CONTENT)

    def create_report(self, config):
        report = ScanReport.objects.create(
            config=config,
            status=ScanReport.DONE,
            result={'summary': {'high': 1, 'medium': 0, 'low': 0}, 'tools': {}},
            scanned_at=timezone.now(),
        )
        report.tools.set([self.tool])
        return report


# ── Config List & File Create ──────────────────────────────────────────────────

class ConfigListTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.url = reverse('tf-config-list', kwargs={'user_pk': self.user.pk})

    def test_list_own_configs(self):
        self.create_config('cfg-1')
        self.create_config('cfg-2')
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp.data['data']), 2)

    def test_list_excludes_other_user_configs(self):
        TerraformConfigService.create_from_text(self.other, 'other-cfg', TF_CONTENT)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp.data['data']), 0)

    def test_list_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_list_unauthenticated(self):
        self.client.force_authenticate(user=None)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_create_from_file(self):
        resp = self.client.post(
            self.url, {'name': 'new-cfg', 'file': make_tf_file()}, format='multipart')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data['data']['name'], 'new-cfg')
        self.assertFalse(resp.data['data']['is_scanned'])
        self.assertTrue(TerraformConfig.objects.filter(
            owner=self.user, name='new-cfg').exists())

    def test_create_duplicate_name_rejected(self):
        self.create_config('dup')
        resp = self.client.post(
            self.url, {'name': 'dup', 'file': make_tf_file()}, format='multipart')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_missing_file_rejected(self):
        resp = self.client.post(self.url, {'name': 'no-file'}, format='multipart')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.post(
            self.url, {'name': 'x', 'file': make_tf_file()}, format='multipart')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Config Text Create ─────────────────────────────────────────────────────────

class ConfigTextCreateTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.url = reverse('tf-config-text-create', kwargs={'user_pk': self.user.pk})

    def test_create_from_text(self):
        resp = self.client.post(self.url, {'name': 'text-cfg', 'content': TF_CONTENT})
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data['data']['name'], 'text-cfg')

    def test_create_duplicate_name_rejected(self):
        self.create_config('dup')
        resp = self.client.post(self.url, {'name': 'dup', 'content': TF_CONTENT})
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_missing_content_rejected(self):
        resp = self.client.post(self.url, {'name': 'no-content'})
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.post(self.url, {'name': 'x', 'content': TF_CONTENT})
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Config Detail / Update / Delete ───────────────────────────────────────────

class ConfigDetailTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.url = reverse('tf-config-detail', kwargs={'config_pk': self.config.pk})

    def test_get_detail(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.data['data']
        self.assertEqual(data['name'], 'my-config')
        self.assertIn('file', data)
        self.assertIsNone(data['report'])

    def test_get_not_found(self):
        resp = self.client.get(
            reverse('tf-config-detail', kwargs={'config_pk': 9999}))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_update_name_only(self):
        resp = self.client.put(self.url, {'name': 'renamed'})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['data']['name'], 'renamed')

    def test_update_name_only_preserves_is_scanned(self):
        self.config.is_scanned = True
        self.config.save()
        resp = self.client.put(self.url, {'name': 'renamed'})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data['data']['is_scanned'])

    def test_update_content_resets_is_scanned(self):
        self.config.is_scanned = True
        self.config.save()
        resp = self.client.put(self.url, {'content': 'resource "aws_s3_bucket" "b" {}'})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(resp.data['data']['is_scanned'])

    def test_update_file_resets_is_scanned(self):
        self.config.is_scanned = True
        self.config.save()
        resp = self.client.put(
            self.url, {'file': make_tf_file('new.tf')}, format='multipart')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(resp.data['data']['is_scanned'])

    def test_update_duplicate_name_rejected(self):
        self.create_config('other-cfg')
        resp = self.client.put(self.url, {'name': 'other-cfg'})
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_update_empty_payload_rejected(self):
        resp = self.client.put(self.url, {})
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_update_file_and_content_together_rejected(self):
        resp = self.client.put(
            self.url,
            {'file': make_tf_file(), 'content': TF_CONTENT},
            format='multipart',
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_update_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.put(self.url, {'name': 'hacked'})
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_delete(self):
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(TerraformConfig.objects.filter(pk=self.config.pk).exists())

    def test_delete_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(TerraformConfig.objects.filter(pk=self.config.pk).exists())


# ── Config Content ─────────────────────────────────────────────────────────────

class ConfigContentTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.url = reverse('tf-config-content', kwargs={'config_pk': self.config.pk})

    def test_get_content(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['data']['content'], TF_CONTENT)

    def test_get_content_forbidden(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Full Scan ──────────────────────────────────────────────────────────────────

class FullScanTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.url = reverse('tf-config-scan-full', kwargs={'config_pk': self.config.pk})

    @patch('autotf.services.ScanService._execute', side_effect=_mock_execute)
    def test_full_scan_returns_done_report(self, _):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.data['data']
        self.assertEqual(data['status'], ScanReport.DONE)
        self.assertIsNotNone(data['scanned_at'])
        self.assertIn('result', data)

    @patch('autotf.services.ScanService._execute', side_effect=_mock_execute)
    def test_full_scan_sets_config_is_scanned(self, _):
        self.client.post(self.url)
        self.config.refresh_from_db()
        self.assertTrue(self.config.is_scanned)

    def test_full_scan_no_enabled_tools_returns_404(self):
        self.tool.is_enabled = False
        self.tool.save()
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_full_scan_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Manual Scan ────────────────────────────────────────────────────────────────

class ManualScanTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.url = reverse('tf-config-scan-manual', kwargs={'config_pk': self.config.pk})

    @patch('autotf.services.ScanService._execute', side_effect=_mock_execute)
    def test_manual_scan_returns_done_report(self, _):
        resp = self.client.post(
            self.url, {'tool_ids': [self.tool.pk]}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['data']['status'], ScanReport.DONE)

    def test_manual_scan_invalid_tool_id_rejected(self):
        resp = self.client.post(self.url, {'tool_ids': [9999]}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_manual_scan_disabled_tool_rejected(self):
        resp = self.client.post(
            self.url, {'tool_ids': [self.tool_disabled.pk]}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_manual_scan_empty_tool_ids_rejected(self):
        resp = self.client.post(self.url, {'tool_ids': []}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_manual_scan_missing_tool_ids_rejected(self):
        resp = self.client.post(self.url, {}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_manual_scan_forbidden_for_other_user(self):
        self.client.force_authenticate(user=self.other)
        resp = self.client.post(
            self.url, {'tool_ids': [self.tool.pk]}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Scan Report ────────────────────────────────────────────────────────────────

class ReportTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.url = reverse('tf-config-report', kwargs={'config_pk': self.config.pk})

    def test_get_report(self):
        self.create_report(self.config)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.data['data']
        self.assertEqual(data['status'], ScanReport.DONE)
        self.assertIn('result', data)
        self.assertIsNotNone(data['scanned_at'])

    def test_get_report_not_found(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_report_forbidden_for_other_user(self):
        self.create_report(self.config)
        self.client.force_authenticate(user=self.other)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_delete_report_clears_is_scanned(self):
        self.create_report(self.config)
        self.config.is_scanned = True
        self.config.save()
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(ScanReport.objects.filter(config=self.config).exists())
        self.config.refresh_from_db()
        self.assertFalse(self.config.is_scanned)

    def test_delete_report_not_found(self):
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_delete_report_forbidden_for_other_user(self):
        self.create_report(self.config)
        self.client.force_authenticate(user=self.other)
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Tool List ──────────────────────────────────────────────────────────────────

class ToolListTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.url = reverse('tf-tool-list')

    def test_list_returns_only_enabled_tools(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        names = [t['name'] for t in resp.data['data']]
        self.assertIn('tfsec', names)
        self.assertNotIn('checkov', names)

    def test_list_unauthenticated(self):
        self.client.force_authenticate(user=None)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_admin_sees_all_tools(self):
        admin = User.objects.create_user(
            username='admin', email='admin@test.com', password='pass', is_staff=True)
        self.client.force_authenticate(user=admin)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        names = [t['name'] for t in resp.data['data']]
        self.assertIn('tfsec', names)
        self.assertIn('checkov', names)

    def test_admin_can_create_tool(self):
        admin = User.objects.create_user(
            username='admin2', email='admin2@test.com', password='pass', is_staff=True)
        self.client.force_authenticate(user=admin)
        payload = {
            'name': 'new-tool', 'version': '1.0.0', 'is_enabled': True,
            'cmd': 'newtool {target_dir}', 'output_format': 'json',
        }
        resp = self.client.post(self.url, payload, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(TerraformTool.objects.filter(name='new-tool').exists())

    def test_non_admin_cannot_create_tool(self):
        payload = {
            'name': 'bad-tool', 'version': '1.0.0', 'is_enabled': True,
            'cmd': 'x', 'output_format': 'json',
        }
        resp = self.client.post(self.url, payload, format='json')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_create_duplicate_tool_name_rejected(self):
        admin = User.objects.create_user(
            username='admin3', email='admin3@test.com', password='pass', is_staff=True)
        self.client.force_authenticate(user=admin)
        payload = {
            'name': 'tfsec', 'version': '2.0.0', 'is_enabled': True,
            'cmd': 'tfsec {target_dir}', 'output_format': 'json',
        }
        resp = self.client.post(self.url, payload, format='json')
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)


# ── Tool Detail ────────────────────────────────────────────────────────────────

class ToolDetailTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            username='admin', email='admin@test.com', password='pass', is_staff=True)
        self.url = reverse('tf-tool-detail', kwargs={'tool_id': self.tool.pk})

    def test_admin_patch_tool(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.patch(self.url, {'version': '2.0.0'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data['data']['version'], '2.0.0')
        self.tool.refresh_from_db()
        self.assertEqual(self.tool.version, '2.0.0')

    def test_admin_patch_disable_tool(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.patch(self.url, {'is_enabled': False}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.tool.refresh_from_db()
        self.assertFalse(self.tool.is_enabled)

    def test_non_admin_cannot_patch_tool(self):
        resp = self.client.patch(self.url, {'version': '9.9.9'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_patch_not_found(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.patch(
            reverse('tf-tool-detail', kwargs={'tool_id': 9999}),
            {'version': '1.0.0'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_admin_delete_tool(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(TerraformTool.objects.filter(pk=self.tool.pk).exists())

    def test_non_admin_cannot_delete_tool(self):
        resp = self.client.delete(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(TerraformTool.objects.filter(pk=self.tool.pk).exists())

    def test_delete_not_found(self):
        self.client.force_authenticate(user=self.admin)
        resp = self.client.delete(
            reverse('tf-tool-detail', kwargs={'tool_id': 9999}))
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)


# ── Apply ──────────────────────────────────────────────────────────────────────

class ApplyTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.url = reverse('tf-config-apply', kwargs={'config_pk': self.config.pk})

    def _make_clean_report(self):
        report = ScanReport.objects.create(
            config=self.config,
            status=ScanReport.DONE,
            result={'summary': {'high': 0, 'medium': 1, 'low': 0}, 'tools': {}},
            scanned_at=timezone.now(),
        )
        report.tools.set([self.tool])
        self.config.is_scanned = True
        self.config.save(update_fields=['is_scanned'])
        return report

    @patch('autotf.services.subprocess.run')
    def test_apply_rejected_when_content_changed_after_scan(self, mock_run):
        self._make_clean_report()
        resp = self.client.put(
            reverse('tf-config-detail', kwargs={'config_pk': self.config.pk}),
            {'content': 'resource "x" "y" {}'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        mock_run.assert_not_called()

    def test_apply_rejected_when_scan_failed(self):
        ScanReport.objects.create(
            config=self.config, status=ScanReport.FAILED,
            result={'summary': {'high': 0, 'medium': 0, 'low': 0}, 'tools': {}},
            scanned_at=timezone.now())
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_apply_no_report_returns_400(self):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_apply_scan_not_done_returns_400(self):
        ScanReport.objects.create(
            config=self.config, status=ScanReport.RUNNING,
            result={}, scanned_at=None)
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_apply_high_severity_returns_400(self):
        ScanReport.objects.create(
            config=self.config, status=ScanReport.DONE,
            result={'summary': {'high': 2, 'medium': 0, 'low': 0}},
            scanned_at=timezone.now())
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    @patch('autotf.services.subprocess.run')
    def test_apply_success_updates_config(self, mock_run):
        self._make_clean_report()
        mock_run.return_value = type('P', (), {'returncode': 0, 'stdout': 'ok', 'stderr': ''})()
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        data = resp.data['data']
        self.assertIsNotNone(data['last_apply_at'])
        self.config.refresh_from_db()
        self.assertEqual(self.config.last_apply_status, 'success')

    @patch('autotf.services.subprocess.run')
    def test_apply_terraform_failure_returns_failed_status(self, mock_run):
        self._make_clean_report()
        mock_run.return_value = type('P', (), {
            'returncode': 1, 'stdout': '', 'stderr': 'error'})()
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.config.refresh_from_db()
        self.assertEqual(self.config.last_apply_status, 'failed')

    def test_apply_forbidden_for_other_user(self):
        self._make_clean_report()
        self.client.force_authenticate(user=self.other)
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


# ── Report HTML / PDF (token auth) ────────────────────────────────────────────

class ReportHTMLTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.report = self.create_report(self.config)
        self.url = reverse('tf-config-report-html', kwargs={'config_pk': self.config.pk})

    def _token(self, user=None):
        from rest_framework_simplejwt.tokens import AccessToken
        return str(AccessToken.for_user(user or self.user))

    def test_html_with_valid_token(self):
        resp = self.client.get(self.url, {'token': self._token()})
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'Scan Report', resp.content)
        self.assertEqual(resp['Content-Type'], 'text/html; charset=utf-8')

    def test_html_missing_token_returns_403(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 403)

    def test_html_invalid_token_returns_403(self):
        resp = self.client.get(self.url, {'token': 'garbage'})
        self.assertEqual(resp.status_code, 403)

    def test_html_other_user_token_returns_403(self):
        resp = self.client.get(self.url, {'token': self._token(self.other)})
        self.assertEqual(resp.status_code, 403)

    def test_html_no_report_returns_404(self):
        self.report.delete()
        resp = self.client.get(self.url, {'token': self._token()})
        self.assertEqual(resp.status_code, 404)

    def test_html_config_not_found_returns_404(self):
        url = reverse('tf-config-report-html', kwargs={'config_pk': 9999})
        resp = self.client.get(url, {'token': self._token()})
        self.assertEqual(resp.status_code, 404)


class ReportPDFTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.report = self.create_report(self.config)
        self.url = reverse('tf-config-report-pdf', kwargs={'config_pk': self.config.pk})

    def _token(self, user=None):
        from rest_framework_simplejwt.tokens import AccessToken
        return str(AccessToken.for_user(user or self.user))

    def test_pdf_with_valid_token(self):
        resp = self.client.get(self.url, {'token': self._token()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertTrue(resp.content.startswith(b'%PDF'))

    def test_pdf_missing_token_returns_403(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 403)

    def test_pdf_invalid_token_returns_403(self):
        resp = self.client.get(self.url, {'token': 'bad'})
        self.assertEqual(resp.status_code, 403)

    def test_pdf_other_user_token_returns_403(self):
        resp = self.client.get(self.url, {'token': self._token(self.other)})
        self.assertEqual(resp.status_code, 403)

    def test_pdf_no_report_returns_404(self):
        self.report.delete()
        resp = self.client.get(self.url, {'token': self._token()})
        self.assertEqual(resp.status_code, 404)

    def test_pdf_config_not_found_returns_404(self):
        url = reverse('tf-config-report-pdf', kwargs={'config_pk': 9999})
        resp = self.client.get(url, {'token': self._token()})
        self.assertEqual(resp.status_code, 404)


# ── Scan execution (real ScanService._execute, tools stubbed) ─────────────────

class ScanExecuteTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.tool2 = TerraformTool.objects.create(
            name='trivy', version='1', is_enabled=True,
            cmd='x', output_format=TerraformTool.OUTPUT_SARIF)

    def _run(self, fake_run_tool):
        with patch.object(ScanService, '_run_tool', side_effect=fake_run_tool):
            ScanService._execute(self.config, [self.tool, self.tool2])
        self.config.refresh_from_db()
        return ScanReport.objects.get(config=self.config)

    def test_each_tool_gets_its_own_directory(self):
        seen = []

        def fake(tool, target_dir, target_file):
            # 模拟 checkov 在目录里留下 results.sarif
            seen.append(sorted(os.listdir(target_dir)))
            open(os.path.join(target_dir, 'results.sarif'), 'w').close()
            with open(target_file) as f:
                self.assertEqual(f.read(), TF_CONTENT)
            return {'items': []}

        report = self._run(fake)
        self.assertEqual(seen, [['main.tf'], ['main.tf']])
        self.assertEqual(report.status, ScanReport.DONE)
        self.assertTrue(self.config.is_scanned)

    def test_tool_error_marks_scan_failed(self):
        def fake(tool, target_dir, target_file):
            if tool.name == 'trivy':
                return {'items': [], 'error': 'tool not found: trivy'}
            return {'items': []}

        report = self._run(fake)
        self.assertEqual(report.status, ScanReport.FAILED)
        self.assertEqual(report.result['failed_tools'], ['trivy'])
        self.assertIn('error', report.result['tools']['trivy'])
        self.assertFalse(self.config.is_scanned)

    def test_critical_counts_as_high(self):
        def fake(tool, target_dir, target_file):
            return {'items': [{'rule_id': 'r', 'severity': 'CRITICAL',
                               'description': '', 'location': ''}]}

        report = self._run(fake)
        self.assertEqual(report.result['summary']['high'], 2)


class ScanParserTests(BaseAutotfTest):
    def _json_tool(self, **kw):
        return TerraformTool(name='t', version='1', items_path='issues',
                             severity_field='rule.severity', **kw)

    def test_json_invalid_output_is_error(self):
        r = ScanService._parse_json('not json', self._json_tool())
        self.assertEqual(r['items'], [])
        self.assertIn('error', r)

    def test_json_tool_errors_field_is_error(self):
        out = json.dumps({'issues': [], 'errors': [{'message': 'Command line arguments support was dropped'}]})
        r = ScanService._parse_json(out, self._json_tool())
        self.assertIn('dropped', r['error'])

    def test_json_missing_items_path_is_error(self):
        r = ScanService._parse_json(json.dumps({'other': []}), self._json_tool())
        self.assertIn('error', r)

    def test_json_empty_issues_is_clean(self):
        r = ScanService._parse_json(json.dumps({'issues': [], 'errors': []}), self._json_tool())
        self.assertEqual(r, {'items': []})

    def test_sarif_invalid_output_is_error(self):
        self.assertIn('error', ScanService._parse_sarif('banner text only'))
        self.assertIn('error', ScanService._parse_sarif(json.dumps({'version': '2.1.0'})))

    def test_run_tool_missing_binary_is_error(self):
        tool = TerraformTool(name='t', version='1', cmd='definitely-not-a-real-tool-xyz {target_dir}')
        with tempfile.TemporaryDirectory() as d:
            r = ScanService._run_tool(tool, d, os.path.join(d, 'main.tf'))
        self.assertIn('tool not found', r['error'])


@unittest.skipUnless(shutil.which('tflint'), 'tflint not installed')
class TflintRealTests(BaseAutotfTest):
    """跑真实 tflint，确认 autotf_init 登记的命令能用、结果能被解析。"""

    def test_seeded_tflint_cmd_finds_issues(self):
        from .management.commands.autotf_init import _build_tools
        spec = next(t for t in _build_tools() if t['name'] == 'tflint')
        spec.pop('version_fn')
        tool = TerraformTool(**spec, version='x')
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'main.tf')
            with open(path, 'w') as f:
                f.write('variable "unused" {}\n')
            r = ScanService._run_tool(tool, d, path)
        self.assertNotIn('error', r)
        rules = {i['rule_id'] for i in r['items']}
        self.assertIn('terraform_unused_declarations', rules)


class SarifSeverityMapTests(BaseAutotfTest):
    """开源版 checkov 所有结果都是 level=error，按 severity_map 定级。"""

    SARIF = json.dumps({'runs': [{
        'tool': {'driver': {'rules': []}},
        'results': [
            {'ruleId': 'CKV_K8S_16', 'level': 'error', 'message': {'text': 'privileged'}},
            {'ruleId': 'CKV_K8S_43', 'level': 'error', 'message': {'text': 'digest'}},
        ],
    }]})

    def _sev(self, severity_map):
        r = ScanService._parse_sarif(self.SARIF, severity_map)
        return {i['rule_id']: i['severity'] for i in r['items']}

    def test_without_map_uses_sarif_level(self):
        self.assertEqual(self._sev({}), {'CKV_K8S_16': 'HIGH', 'CKV_K8S_43': 'HIGH'})

    def test_rule_map_with_default(self):
        self.assertEqual(
            self._sev({'*': 'MEDIUM', 'CKV_K8S_16': 'HIGH'}),
            {'CKV_K8S_16': 'HIGH', 'CKV_K8S_43': 'MEDIUM'})

    def test_seeded_checkov_map(self):
        from .checkov_severity import CHECKOV_SEVERITY_MAP
        self.assertEqual(
            self._sev(CHECKOV_SEVERITY_MAP),
            {'CKV_K8S_16': 'HIGH', 'CKV_K8S_43': 'MEDIUM'})

    def test_run_tool_passes_tool_severity_map(self):
        tool = TerraformTool(name='checkov', version='1', cmd='true',
                             output_format=TerraformTool.OUTPUT_SARIF,
                             severity_map={'*': 'LOW'})
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'results.sarif'), 'w') as f:
                f.write(self.SARIF)
            r = ScanService._run_tool(tool, d, os.path.join(d, 'main.tf'))
        self.assertEqual({i['severity'] for i in r['items']}, {'LOW'})



# ── Persistent state / destroy ────────────────────────────────────────────────

def _write_state(config, managed=1, data=0):
    """在配置的工作目录写一个假的 terraform.tfstate。"""
    workdir = TerraformStateService.workdir(config)
    workdir.mkdir(parents=True, exist_ok=True)
    resources = (
        [{'mode': 'managed', 'type': 't', 'name': f'm{i}', 'instances': [{}]} for i in range(managed)]
        + [{'mode': 'data', 'type': 't', 'name': f'd{i}', 'instances': [{}]} for i in range(data)]
    )
    (workdir / 'terraform.tfstate').write_text(json.dumps({'version': 4, 'resources': resources}))


def _ok_proc(*args, **kwargs):
    return type('P', (), {'returncode': 0, 'stdout': 'ok', 'stderr': ''})()


class StateTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        ScanReport.objects.create(
            config=self.config, status=ScanReport.DONE,
            result={'summary': {'high': 0, 'medium': 0, 'low': 0}, 'tools': {}},
            scanned_at=timezone.now()).tools.set([self.tool])
        self.config.is_scanned = True
        self.config.save(update_fields=['is_scanned'])
        self.apply_url = reverse('tf-config-apply', kwargs={'config_pk': self.config.pk})
        self.destroy_url = reverse('tf-config-destroy', kwargs={'config_pk': self.config.pk})
        self.detail_url = reverse('tf-config-detail', kwargs={'config_pk': self.config.pk})

    def test_managed_resource_count_ignores_data_sources(self):
        self.assertEqual(TerraformStateService.managed_resource_count(self.config), 0)
        _write_state(self.config, managed=2, data=3)
        self.assertEqual(TerraformStateService.managed_resource_count(self.config), 2)

    @patch('autotf.services.subprocess.run', side_effect=_ok_proc)
    def test_apply_reuses_same_workdir(self, mock_run):
        self.client.post(self.apply_url)
        self.client.post(self.apply_url)
        cwds = {str(c.kwargs['cwd']) for c in mock_run.call_args_list}
        self.assertEqual(cwds, {str(TerraformStateService.workdir(self.config))})
        main_tf = TerraformStateService.workdir(self.config) / 'main.tf'
        self.assertEqual(main_tf.read_text(), TF_CONTENT)

    def test_detail_reports_managed_resources(self):
        _write_state(self.config, managed=3)
        resp = self.client.get(self.detail_url)
        self.assertEqual(resp.data['data']['managed_resources'], 3)

    def test_delete_blocked_while_resources_managed(self):
        _write_state(self.config, managed=1)
        resp = self.client.delete(self.detail_url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(TerraformConfig.objects.filter(pk=self.config.pk).exists())

    def test_delete_removes_workdir_when_empty(self):
        _write_state(self.config, managed=0)
        workdir = TerraformStateService.workdir(self.config)
        resp = self.client.delete(self.detail_url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertFalse(workdir.exists())

    def test_destroy_nothing_returns_400(self):
        resp = self.client.post(self.destroy_url)
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    @patch('autotf.services.subprocess.run', side_effect=_ok_proc)
    def test_destroy_runs_terraform_destroy(self, mock_run):
        _write_state(self.config, managed=1)
        resp = self.client.post(self.destroy_url)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(mock_run.call_args_list[-1].args[0][1], 'destroy')
        self.config.refresh_from_db()
        self.assertEqual(self.config.last_apply_action, TerraformConfig.ACTION_DESTROY)
        self.assertEqual(self.config.last_apply_status, TerraformConfig.APPLY_SUCCESS)

    def test_destroy_forbidden_for_other_user(self):
        _write_state(self.config, managed=1)
        self.client.force_authenticate(user=self.other)
        resp = self.client.post(self.destroy_url)
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_clear_command_refuses_when_resources_managed(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        _write_state(self.config, managed=1)
        with self.assertRaises(CommandError):
            call_command('autotf_clear', stdout=open(os.devnull, 'w'), stderr=open(os.devnull, 'w'))
        self.assertTrue(TerraformConfig.objects.filter(pk=self.config.pk).exists())


@unittest.skipUnless(shutil.which('terraform'), 'terraform not installed')
class RealTerraformStateTests(BaseAutotfTest):
    """用真实 terraform 跑 apply → 再 apply → destroy（terraform_data 是内置资源，不需下载 provider）。"""

    REAL_TF = 'resource "terraform_data" "x" {\n  input = "v1"\n}\n'

    def setUp(self):
        super().setUp()
        self.config = TerraformConfigService.create_from_text(
            owner=self.user, name='real', content=self.REAL_TF)
        ScanReport.objects.create(
            config=self.config, status=ScanReport.DONE,
            result={'summary': {'high': 0, 'medium': 0, 'low': 0}, 'tools': {}},
            scanned_at=timezone.now()).tools.set([self.tool])
        self.config.is_scanned = True
        self.config.save(update_fields=['is_scanned'])
        self.apply_url = reverse('tf-config-apply', kwargs={'config_pk': self.config.pk})
        self.destroy_url = reverse('tf-config-destroy', kwargs={'config_pk': self.config.pk})

    def test_apply_twice_then_destroy(self):
        with override_settings(TF_BIN=shutil.which('terraform')):
            for _ in range(2):  # 第二次 apply 必须基于已有 state 成功
                resp = self.client.post(self.apply_url)
                self.config.refresh_from_db()
                self.assertEqual(self.config.last_apply_status, 'success', self.config.last_apply_output)
                self.assertEqual(TerraformStateService.managed_resource_count(self.config), 1)
            self.assertIn('No changes', self.config.last_apply_output)

            resp = self.client.post(self.destroy_url)
            self.assertEqual(resp.status_code, status.HTTP_200_OK)
            self.config.refresh_from_db()
            self.assertEqual(self.config.last_apply_status, 'success', self.config.last_apply_output)
            self.assertEqual(TerraformStateService.managed_resource_count(self.config), 0)


# ── terraform_validate is required ────────────────────────────────────────────

class RequiredValidateTests(BaseAutotfTest):
    def setUp(self):
        super().setUp()
        self.config = self.create_config()
        self.validate = TerraformTool.objects.create(
            name='terraform_validate', version='1', is_enabled=True)

    @patch('autotf.services.ScanService._execute', side_effect=_mock_execute)
    def test_manual_scan_always_includes_validate(self, mock_exec):
        url = reverse('tf-config-scan-manual', kwargs={'config_pk': self.config.pk})
        resp = self.client.post(url, {'tool_ids': [self.tool.id]}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        names = {t.name for t in mock_exec.call_args.args[1]}
        self.assertEqual(names, {'tfsec', 'terraform_validate'})

    def _clean_report(self, tools):
        ScanReport.objects.create(
            config=self.config, status=ScanReport.DONE,
            result={'summary': {'high': 0, 'medium': 0, 'low': 0}, 'tools': {}},
            scanned_at=timezone.now()).tools.set(tools)
        self.config.is_scanned = True
        self.config.save(update_fields=['is_scanned'])

    def test_apply_rejected_without_validate_in_report(self):
        self._clean_report([self.tool])
        resp = self.client.post(reverse('tf-config-apply', kwargs={'config_pk': self.config.pk}))
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    @patch('autotf.services.subprocess.run', side_effect=_ok_proc)
    def test_apply_allowed_with_validate_in_report(self, _):
        self._clean_report([self.tool, self.validate])
        resp = self.client.post(reverse('tf-config-apply', kwargs={'config_pk': self.config.pk}))
        self.assertEqual(resp.status_code, status.HTTP_200_OK)

    def test_tool_list_marks_validate_required(self):
        resp = self.client.get(reverse('tf-tool-list'))
        flags = {t['name']: t['is_required'] for t in resp.data['data']}
        self.assertEqual(flags, {'tfsec': False, 'terraform_validate': True})
