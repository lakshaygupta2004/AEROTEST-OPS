"""Serial, bounded audit of this project's deployed replay profile; no live integrations."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import ssl
import time
from datetime import datetime, timezone
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import httpx
from openpyxl import load_workbook

FRONTEND = 'https://aerotest-ops.vercel.app'
BACKEND = 'https://aerotest-ops-backend.onrender.com'
REPOSITORY = 'https://api.github.com/repos/lakshaygupta2004/AEROTEST-OPS'
PUBLIC_RUN = 'RUN-20000101-000000'


def token(page: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', page)
    if match is None:
        raise ValueError('Expected CSRF field was missing')
    return match.group(1)


def junit_cases_pass(nodes) -> bool:
    return bool(nodes) and not any(
        child.tag in ('failure', 'error', 'skipped')
        for node in nodes for child in node
    )


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ReadRetryClient(httpx.Client):
    """Retry transient GET transport failures only; never replay POST actions."""
    def get(self, *args, **kwargs):
        for attempt in range(3):
            try:
                return super().get(*args, **kwargs)
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
        raise RuntimeError('Unreachable read retry state')


class Audit:
    def __init__(self, output: Path):
        self.output = output
        self.report = {'started_at': datetime.now(timezone.utc).isoformat(),
                       'frontend': FRONTEND, 'backend': BACKEND,
                       'scope': 'Serial hosted synthetic replay and access-boundary verification',
                       'live_integrations_executed': False, 'checks': [], 'downloads': {}}
        self.persist()

    def persist(self):
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.output.write_text(json.dumps(self.report, indent=2), encoding='utf-8')

    def check(self, name, passed, detail=None):
        self.report['checks'].append({'name': name, 'passed': bool(passed), 'detail': detail})
        self.persist()

    def blocked(self, name, detail):
        self.report['checks'].append({'name': name, 'passed': None, 'status': 'BLOCKED', 'detail': detail})
        self.persist()

    def run(self, owner_file: Path | None):
        with ReadRetryClient(verify=ssl.create_default_context(), timeout=90,
                          follow_redirects=False, headers={'User-Agent': 'AEROTEST-OPS-bounded-audit'}) as client:
            landing = client.get(FRONTEND + '/').raise_for_status()
            self.check('frontend_content_and_backend_link', 'AEROTEST OPS' in landing.text and BACKEND in landing.text and 'KEY7' in landing.text)
            self.check('frontend_has_no_unresolved_build_tokens', '__BACKEND_URL__' not in landing.text)
            poster = client.get(FRONTEND + '/poster.svg').raise_for_status()
            svg = ET.fromstring(poster.content)
            self.check('poster_svg_dimensions', svg.get('width') == '1200' and svg.get('height') == '630')
            self.report['poster_sha256'] = digest(poster.content)
            self.check('frontend_css', client.get(FRONTEND + '/styles.css').status_code == 200)
            repository = client.get(REPOSITORY).raise_for_status().json()
            self.check('repository_is_public_and_links_live_site', repository.get('private') is False and str(repository.get('homepage', '')).rstrip('/') == FRONTEND)
            readme = client.get('https://raw.githubusercontent.com/lakshaygupta2004/AEROTEST-OPS/main/README.md').raise_for_status().text
            self.check('readme_lists_both_deployments_and_poster', FRONTEND in readme and BACKEND in readme and 'web/poster.svg' in readme)

        with ReadRetryClient(base_url=BACKEND, verify=ssl.create_default_context(), timeout=300,
                          follow_redirects=False) as guest:
            health = guest.get('/api/health').raise_for_status().json()
            if health.get('mode') != 'public_synthetic_replay' or health.get('integrations_enabled') is not False:
                raise RuntimeError('Unexpected hosting policy; stop without performing mutations')
            self.check('health_is_explicit_hosted_replay', health.get('status') == 'ok')
            self.check('owner_configured', health.get('owner_configured') is True)
            for path in ('/', '/runs', '/reports', '/demo', '/owner/login'):
                response = guest.get(path)
                self.check('public_page:' + path, response.status_code == 200 and 'AEROTEST OPS' in response.text)
                self.check('private_no_store:' + path, 'no-store' in response.headers.get('cache-control', ''))
            page = guest.get('/demo').raise_for_status()
            csrf = token(page.text)
            for label, kwargs in (
                ('missing_csrf', {'data': {}}),
                ('invalid_csrf', {'data': {'csrf_token': 'invalid-audit-token'}}),
                ('source_override', {'data': {'csrf_token': csrf, 'story_id': 'KEY-7'}}),
                ('ai_override', {'data': {'csrf_token': csrf, 'use_openai': 'true'}}),
                ('query_override', {'params': {'story_id': 'KEY-7'}, 'data': {'csrf_token': csrf}}),
                ('json_override', {'json': {'story_id': 'KEY-7'}, 'headers': {'X-CSRF-Token': csrf}}),
            ):
                response = guest.post('/demo', **kwargs)
                self.check('rejected_demo_input:' + label, response.status_code == 400)
            response = guest.post('/demo', data={'csrf_token': csrf})
            self.check('demo_create_or_reuse', response.status_code in (302, 303) and response.headers.get('location') == '/run/' + PUBLIC_RUN)
            if response.status_code not in (302, 303):
                raise RuntimeError('Demo unavailable; no generation retry attempted')
            self.report['run_id'] = PUBLIC_RUN
            for suffix in ('', '/requirements', '/scenarios', '/test-cases', '/automation', '/execution', '/reports', '/rtm', '/evidence'):
                response = guest.get('/run/' + PUBLIC_RUN + suffix)
                self.check('public_run_page:' + suffix, response.status_code == 200 and PUBLIC_RUN in response.text and 'Traceback (most recent call last)' not in response.text)
            for path in ('/runs/new', '/api/jira/projects', '/api/model-status', '/api/runs/agent3-sources',
                         '/run/RUN-20261130-113828', '/api/runs/RUN-20261130-113828/status',
                         '/run/invalid/requirements', '/run/RUN-20000101-000000/artifact/unknown',
                         '/run/RUN-20000101-000000/artifact/%2E%2E%5C.env', '/.env'):
                response = guest.get(path)
                self.check('unavailable_or_private_route:' + path, response.status_code in (400, 401, 403, 404) and 'Traceback (most recent call last)' not in response.text)
            for path in ('/runs/new', f'/run/{PUBLIC_RUN}/automation/prebooking',
                         f'/run/{PUBLIC_RUN}/evidence/mysql', f'/api/runs/{PUBLIC_RUN}/chat'):
                response = guest.post(path, data={'csrf_token': csrf})
                self.check('guest_mutation_denied:' + path, response.status_code == 403)
            response = guest.put('/demo', data={'csrf_token': csrf})
            self.check('unsupported_method_denied', response.status_code in (403, 405))

            run_response = guest.get(f'/run/{PUBLIC_RUN}/artifact/run').raise_for_status()
            run = run_response.json()
            self.check('public_run_is_synthetic', run.get('public_demo') is True and run.get('story_id') == 'DEMO-1' and not run.get('source_issue'))
            execution = run.get('execution') or {}
            self.check('execution_is_replay_not_live', execution.get('live_execution') is not True and 'REPLAY' in str(execution.get('execution_mode', '')))
            self.report['execution_mode'] = execution.get('execution_mode')
            requirements = {x['id'] for x in run.get('requirements', [])}
            scenarios = {x['id'] for x in run.get('scenarios', [])}
            cases = {x['id'] for x in run.get('cases', [])}
            self.check('nonempty_design_artifacts', bool(requirements and scenarios and cases))
            self.check('scenario_requirement_references', all(set(x.get('requirement_ids', [])) <= requirements for x in run.get('scenarios', [])))
            self.check('case_scenario_references', all(x.get('scenario_id') in scenarios for x in run.get('cases', [])))
            self.check('case_steps_have_observations', all(x.get('steps') and all(step.get('action') and step.get('expected_observation') for step in x['steps']) for x in run.get('cases', [])))
            catalog = guest.get('/run/' + PUBLIC_RUN).raise_for_status().text
            artifact_names = sorted(set(re.findall(r'/run/' + PUBLIC_RUN + r'/artifact/([A-Za-z0-9_\-]+)(?:["/])', catalog)))
            self.check('download_catalog_nonempty', len(artifact_names) >= 10)
            downloads = {}
            for key in artifact_names:
                response = guest.get(f'/run/{PUBLIC_RUN}/artifact/{key}')
                if (response.status_code == 403 and 'zscaler' in response.headers.get('server', '').lower()
                        and 'Internet Security by Zscaler' in response.text):
                    self.blocked('download:' + key, {'http_status': 403, 'source': 'Zscaler network policy',
                                                   'action': 'Not bypassed; not counted as a passed download'})
                    continue
                ok = response.status_code == 200 and bool(response.content)
                self.check('download:' + key, ok, {'bytes': len(response.content), 'status': response.status_code})
                if not ok:
                    continue
                downloads[key] = response.content
                self.report['downloads'][key] = {'size_bytes': len(response.content), 'sha256': digest(response.content)}
            for key in ('agent_workbook', 'rtm_excel'):
                book = load_workbook(io.BytesIO(downloads[key]), read_only=True, data_only=True)
                self.check('workbook_readable:' + key, bool(book.sheetnames), book.sheetnames)
                if key == 'agent_workbook':
                    self.check('six_agent_workbook_sheets', all(any(f'Agent {i}' in name for name in book.sheetnames) for i in range(1, 7)))
                book.close()
            rtm = json.loads(downloads['rtm'])
            self.check('rtm_references_existing_ids', all(row.get('requirement_id') in requirements and set(row.get('test_case_ids', [])) <= cases for row in rtm.get('rows', [])))
            junit = ET.fromstring(downloads['junit_xml'])
            nodes = junit.findall('.//testcase')
            self.check('junit_real_passing_cases', junit_cases_pass(nodes))
            self.report['replay_pytest_cases'] = len(nodes)
            self.check('junit_node_mapping', all(any(node_id.endswith('::' + node.get('name', '')) for node_id in execution.get('pytest_node_ids', [])) for node in nodes))
            manifest = json.loads(downloads['evidence_manifest'])
            self.check('manifest_replay_label', manifest.get('live_execution') is not True and 'LIVE_BROWSER' not in str(manifest.get('execution_mode', '')))
            file_bytes = {}
            for key, data in downloads.items():
                relative = str(run.get('artifacts', {}).get(key, ''))
                marker = f'runs/{PUBLIC_RUN}/'
                if marker in relative:
                    file_bytes[relative.split(marker, 1)[1]] = data
                elif key == 'extent_report':
                    # Publication copies the run report to outputs/<run>; its bytes are unchanged.
                    file_bytes['reports/AEROTEST_OPS_Extent_Report.html'] = data
            for key, data in downloads.items():
                if not data.startswith(b'PK') or key in ('agent_workbook', 'rtm_excel'):
                    continue
                with ZipFile(io.BytesIO(data)) as archive:
                    self.check('zip_integrity:' + key, archive.testzip() is None)
                    names = archive.namelist()
                    self.check('zip_safe_paths:' + key, all(not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts and '\\' not in name and ':' not in name for name in names))
                    self.check('zip_excludes_local_credentials:' + key, all(not any(part in ('.env', '.venv', '__pycache__', 'config.properties') for part in PurePosixPath(name).parts) for name in names))
                    if 'REPORT_PACK_MANIFEST.json' in names:
                        declared = json.loads(archive.read('REPORT_PACK_MANIFEST.json'))['files']
                        self.check('pack_manifest_covers_members', set(declared) == set(names) - {'REPORT_PACK_MANIFEST.json'})
                        for name, record in declared.items():
                            self.check('pack_member_sha:' + name, digest(archive.read(name)) == (record['sha256'] if isinstance(record, dict) else record))
                            if name.startswith('run/'):
                                file_bytes[name[4:]] = archive.read(name)
            for name, expected in manifest.get('files', {}).items():
                self.check('execution_manifest_sha:' + name, name in file_bytes and digest(file_bytes[name]) == expected)
            page = guest.get('/demo').raise_for_status()
            reused = guest.post('/demo', data={'csrf_token': token(page.text)})
            self.check('repeat_submission_reuses_fixed_run', reused.headers.get('location') == '/run/' + PUBLIC_RUN)
            for key in ('run', 'junit_xml', 'evidence_manifest', 'agent_workbook'):
                current = guest.get(f'/run/{PUBLIC_RUN}/artifact/{key}').raise_for_status().content
                self.check('reuse_preserves_artifact:' + key, current == downloads[key])

        if owner_file is not None:
            with ReadRetryClient(base_url=BACKEND, verify=ssl.create_default_context(), timeout=90,
                              follow_redirects=False) as owner:
                page = owner.get('/owner/login').raise_for_status()
                response = owner.post('/owner/login', data={'csrf_token': token(page.text), 'password': 'invalid-deployment-audit-password'})
                self.check('wrong_owner_password_rejected', response.status_code == 401)
                page = owner.get('/owner/login').raise_for_status()
                lines = owner_file.read_text(encoding='utf-8').splitlines()
                password = lines[1] if lines[0].startswith('Owner password') else lines[0]
                response = owner.post('/owner/login', data={'csrf_token': token(page.text), 'password': password})
                password = None
                self.check('owner_login_succeeds', response.status_code in (302, 303))
                self.check('owner_cookie_secure', all(cookie.secure and 'HttpOnly' in cookie._rest for cookie in owner.cookies.jar))
                page = owner.get('/runs/new')
                self.check('owner_design_ui_accessible', page.status_code == 200 and 'New Run' in page.text)
                csrf = token(page.text)
                blocked = owner.post('/runs/new', data={'csrf_token': csrf, 'source_mode': 'jira', 'story_id': 'DEMO-1'})
                self.check('owner_integration_gate_remains_closed', blocked.status_code == 403)
                immutable = owner.post(f'/run/{PUBLIC_RUN}/automation', data={'csrf_token': csrf})
                self.check('owner_cannot_mutate_public_evidence', immutable.status_code == 403)
                response = owner.post('/owner/logout', data={'csrf_token': csrf})
                self.check('owner_logout', response.status_code in (302, 303))
                self.check('owner_access_revoked_after_logout', owner.get('/runs/new').status_code == 403)
        else:
            self.report['owner_checks'] = 'NOT_RUN: no private owner password file supplied'
        failures = [x for x in self.report['checks'] if x['passed'] is False]
        blocked = [x for x in self.report['checks'] if x.get('status') == 'BLOCKED']
        status = 'FAIL' if failures else 'PASS_WITH_BLOCKED_CHECKS' if blocked else 'PASS'
        self.report.update(status=status, completed_at=datetime.now(timezone.utc).isoformat(),
                           summary={'checks': len(self.report['checks']), 'failures': len(failures),
                                    'blocked': len(blocked), 'downloads': len(self.report['downloads'])})
        self.persist()
        return not failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('handover/deployment-audit.json'))
    parser.add_argument('--owner-password-file', type=Path)
    args = parser.parse_args()
    audit = Audit(args.output)
    try:
        passed = audit.run(args.owner_password_file)
    except Exception as error:
        audit.report.update(status='INCOMPLETE', error_type=type(error).__name__, completed_at=datetime.now(timezone.utc).isoformat())
        audit.persist()
        print(json.dumps({'status': 'INCOMPLETE', 'error_type': type(error).__name__, 'output': str(args.output)}))
        return 1
    print(json.dumps({'status': audit.report['status'], **audit.report['summary'], 'output': str(args.output)}))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
