from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from agent_platform.config import (
    JIRA_EMAIL,
    JIRA_MCP_BEARER_TOKEN,
    JIRA_MCP_URL,
    JIRA_URL,
    JIRA_API_TOKEN,
)
from agent_platform.guardrails.input_validation import validate_project_key, validate_story_id
from agent_platform.services.source_section_parser import parse_source_sections, source_section_lines


class JiraClientError(RuntimeError):
    """Raised when a Jira issue request cannot be completed."""


class JiraIssueClient:
    def __init__(
        self,
        *,
        base_url: str = JIRA_URL,
        email: str = JIRA_EMAIL,
        api_token: str = JIRA_API_TOKEN,
        transport: httpx.BaseTransport | None = None,
    ):
        self._base_url = base_url.strip().rstrip("/")
        self._email = email.strip()
        self._api_token = api_token.strip()
        self._transport = transport

    def list_projects(self) -> list[dict[str, str]]:
        parsed_url = urlsplit(self._base_url)
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise JiraClientError("JIRA_URL must be an HTTPS URL.")
        if not self._email or not self._api_token:
            raise JiraClientError(
                "Jira credentials are not configured. Set JIRA_EMAIL and JIRA_API_TOKEN in the project .env."
            )
        projects = []
        try:
            with httpx.Client(
                timeout=httpx.Timeout(30.0, connect=10.0),
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                start_at = 0
                while start_at < 1000:
                    response = client.get(
                        f"{self._base_url}/rest/api/3/project/search",
                        params={"startAt": start_at, "maxResults": 100},
                        auth=(self._email, self._api_token),
                        headers={"Accept": "application/json"},
                    )
                    self._raise_for_jira_response(response, "PROJECTS")
                    payload = response.json()
                    values = payload.get("values") if isinstance(payload, dict) else None
                    if not isinstance(values, list):
                        raise JiraClientError("Jira returned an invalid project list.")
                    for item in values:
                        if isinstance(item, dict) and isinstance(item.get("key"), str):
                            projects.append({
                                "key": item["key"],
                                "name": str(item.get("name") or item["key"]),
                                "project_type": str(item.get("projectTypeKey") or ""),
                            })
                    if payload.get("isLast", True) or not values:
                        break
                    start_at += len(values)
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira project lookup timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira project lookup.") from error
        return projects

    def create_issue(
        self,
        project_key: str,
        summary: str,
        description: str,
        *,
        issue_type: str | None = "Task",
        acceptance_criteria: list[str] | None = None,
        idempotency_label: str | None = None,
    ) -> dict[str, Any]:
        project_key = validate_project_key(project_key)
        summary = summary.strip()
        if not summary:
            raise JiraClientError("Jira issue summary is required.")
        if idempotency_label:
            if not re.fullmatch(r"aerotest-defect-[A-Z0-9-]{5,32}", idempotency_label):
                raise JiraClientError("Jira defect idempotency label is invalid.")
            existing = self.find_issue_by_label(project_key, idempotency_label)
            if existing is not None:
                return existing
        if issue_type is None:
            defaults = [item for item in self.list_issue_types(project_key) if item["is_default"]]
            if len(defaults) != 1:
                raise JiraClientError(
                    "The Jira project does not expose exactly one configured default issue type."
                )
            issue_type = defaults[0]["name"]
        adf: dict[str, Any] = {
            "type": "doc",
            "version": 1,
            "content": [{
                "type": "paragraph",
                "content": [{"type": "text", "text": description.strip()}],
            }],
        }
        if acceptance_criteria:
            adf["content"].append({
                "type": "bulletList",
                "content": [
                    {"type": "listItem", "content": [{"type": "paragraph", "content": [{"type": "text", "text": item}]}]}
                    for item in acceptance_criteria if item.strip()
                ],
            })
        if not self._email or not self._api_token:
            raise JiraClientError("Jira credentials are not configured.")
        fields: dict[str, Any] = {
            "project": {"key": project_key},
            "summary": summary,
            "description": adf,
            "issuetype": {"name": issue_type},
        }
        if idempotency_label:
            fields["labels"] = [idempotency_label]
        try:
            with httpx.Client(timeout=30.0, follow_redirects=False, transport=self._transport) as client:
                response = client.post(
                    f"{self._base_url}/rest/api/3/issue",
                    json={"fields": fields},
                    auth=(self._email, self._api_token),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                )
            if response.status_code not in {200, 201}:
                raise JiraClientError(f"Jira issue creation failed (HTTP {response.status_code}).")
            key = str(response.json().get("key") or "").strip()
            if not key:
                raise JiraClientError("Jira issue creation returned no issue key.")
            return self.fetch_issue(key)
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira issue creation timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira issue creation.") from error

    def list_issue_types(self, project_key: str) -> list[dict[str, Any]]:
        project_key = validate_project_key(project_key)
        if not self._email or not self._api_token:
            raise JiraClientError("Jira credentials are not configured.")
        try:
            with httpx.Client(
                timeout=httpx.Timeout(30.0, connect=10.0),
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = client.get(
                    f"{self._base_url}/rest/api/3/issue/createmeta/{project_key}/issuetypes",
                    auth=(self._email, self._api_token),
                    headers={"Accept": "application/json"},
                )
            self._raise_for_jira_response(response, project_key)
            payload = response.json()
            issue_types = payload.get("issueTypes") if isinstance(payload, dict) else None
            if not isinstance(issue_types, list):
                raise JiraClientError("Jira returned invalid issue-type metadata.")
            return [
                {
                    "id": str(item.get("id") or ""),
                    "name": str(item.get("name") or ""),
                    "is_default": item.get("isDefault") is True,
                }
                for item in issue_types
                if isinstance(item, dict) and isinstance(item.get("name"), str)
            ]
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira issue-type lookup timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira issue-type lookup.") from error

    def find_issue_by_label(
        self,
        project_key: str,
        label: str,
    ) -> dict[str, Any] | None:
        project_key = validate_project_key(project_key)
        if not self._email or not self._api_token:
            raise JiraClientError("Jira credentials are not configured.")
        jql = f'project = "{project_key}" AND labels = "{label}"'
        try:
            with httpx.Client(
                timeout=httpx.Timeout(30.0, connect=10.0),
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = client.get(
                    f"{self._base_url}/rest/api/3/search/jql",
                    params={"jql": jql, "maxResults": 2, "fields": "key"},
                    auth=(self._email, self._api_token),
                    headers={"Accept": "application/json"},
                )
            self._raise_for_jira_response(response, project_key)
            payload = response.json()
            issues = payload.get("issues") if isinstance(payload, dict) else None
            if not isinstance(issues, list):
                raise JiraClientError("Jira returned invalid idempotency-search results.")
            if len(issues) > 1:
                raise JiraClientError("More than one Jira issue has this defect idempotency label.")
            if not issues:
                return None
            key = str(issues[0].get("key") or "").strip()
            if not key:
                raise JiraClientError("Jira idempotency search returned an issue without a key.")
            return self.fetch_issue(key)
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira idempotency lookup timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira idempotency lookup.") from error

    def update_issue(self, issue_key: str, summary: str, description: str) -> None:
        normalized_key = validate_story_id(issue_key)
        summary = summary.strip()
        if not summary:
            raise JiraClientError("Jira issue summary is required.")
        if not self._email or not self._api_token:
            raise JiraClientError("Jira credentials are not configured.")
        adf = {
            "type": "doc",
            "version": 1,
            "content": [{
                "type": "paragraph",
                "content": [{"type": "text", "text": description.strip()}],
            }],
        }
        try:
            with httpx.Client(
                timeout=30.0, follow_redirects=False, transport=self._transport,
            ) as client:
                response = client.put(
                    f"{self._base_url}/rest/api/3/issue/{normalized_key}",
                    json={"fields": {"summary": summary, "description": adf}},
                    auth=(self._email, self._api_token),
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                )
            if response.status_code not in {200, 204}:
                raise JiraClientError(
                    f"Jira issue update failed (HTTP {response.status_code})."
                )
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira issue update timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira issue update.") from error

    def fetch_issue_status(self, issue_key: str) -> dict[str, Any]:
        normalized_key = validate_story_id(issue_key)
        parsed = urlsplit(self._base_url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise JiraClientError("JIRA_URL must be an HTTPS URL.")
        if not self._email or not self._api_token:
            raise JiraClientError("Jira credentials are not configured.")
        try:
            with httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=False, transport=self._transport) as client:
                response = client.get(
                    f"{self._base_url}/rest/api/3/issue/{normalized_key}",
                    params={"fields": "status,resolution,updated"},
                    auth=(self._email, self._api_token), headers={"Accept": "application/json"},
                )
            self._raise_for_jira_response(response, normalized_key)
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("key") != normalized_key:
                raise JiraClientError("Jira returned an unexpected status issue key.")
            fields = payload.get("fields")
            if not isinstance(fields, dict) or not isinstance(fields.get("status"), dict):
                raise JiraClientError("Jira returned invalid status fields.")
            status = fields["status"]
            category = status.get("statusCategory") or {}
            resolution = fields.get("resolution") or {}
            if not isinstance(status.get("name"), str) or not status["name"].strip() or not isinstance(category, dict) or not isinstance(resolution, dict):
                raise JiraClientError("Jira returned invalid status metadata.")
            return {
                "key": normalized_key, "status": status["name"],
                "status_category": str(category.get("key") or ""),
                "resolution": str(resolution.get("name") or ""),
                "updated": str(fields.get("updated") or ""),
            }
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira status lookup timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira status lookup.") from error
        except ValueError as error:
            raise JiraClientError("Jira returned invalid status JSON.") from error

    def fetch_issue(self, issue_key: str) -> dict[str, Any]:
        normalized_key = validate_story_id(issue_key)
        parsed_url = urlsplit(self._base_url)
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise JiraClientError("JIRA_URL must be an HTTPS URL.")
        if not self._email or not self._api_token:
            raise JiraClientError(
                "Jira credentials are not configured. Set JIRA_EMAIL and JIRA_API_TOKEN in the project .env."
            )

        try:
            with httpx.Client(
                timeout=httpx.Timeout(30.0, connect=10.0),
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                issue_response = client.get(
                    f"{self._base_url}/rest/api/3/issue/{normalized_key}",
                    params={"fields": "*all"},
                    auth=(self._email, self._api_token),
                    headers={"Accept": "application/json"},
                )
                self._raise_for_jira_response(issue_response, normalized_key)
                issue = issue_response.json()
                fields = issue.get("fields")
                if not isinstance(fields, dict):
                    raise JiraClientError("Jira returned an invalid issue fields object.")
                if (issue.get("key") or "").upper() != normalized_key:
                    raise JiraClientError(
                        f"Jira returned an unexpected issue for {normalized_key}."
                    )

                field_response = client.get(
                    f"{self._base_url}/rest/api/3/field",
                    auth=(self._email, self._api_token),
                    headers={"Accept": "application/json"},
                )
                self._raise_for_jira_response(field_response, normalized_key)
                field_data = field_response.json()
                if not isinstance(field_data, list):
                    raise JiraClientError("Jira returned invalid field metadata.")
                field_names = {
                    item["id"]: item["name"]
                    for item in field_data
                    if isinstance(item, dict)
                    and isinstance(item.get("id"), str)
                    and isinstance(item.get("name"), str)
                }
        except httpx.TimeoutException as error:
            raise JiraClientError("Jira request timed out.") from error
        except httpx.RequestError as error:
            raise JiraClientError("Could not connect to Jira.") from error

        named_fields: dict[str, str] = {}
        categorized_fields: dict[str, list[str]] = {
            "acceptance_criteria": [],
            "business_rules": [],
            "dependencies": [],
        }
        for field_id, value in fields.items():
            field_name = field_names.get(field_id, "")
            normalized_name = field_name.casefold()
            category = self._field_category(normalized_name)
            if not category:
                continue
            text = self.adf_to_text(value).strip()
            if not text:
                continue
            named_fields[field_name] = text
            if category in {"acceptance_criteria", "business_rules"}:
                categorized_fields[category].extend(
                    self._split_requirement_field(text, category)
                )
            else:
                categorized_fields[category].extend(self._split_statements(text))

        raw_description = self.adf_to_text(fields.get("description")).strip()
        description, body_criteria, body_rules = self._split_description(raw_description)
        categorized_fields["acceptance_criteria"].extend(body_criteria)
        categorized_fields["business_rules"].extend(body_rules)

        actual_key = issue["key"]
        return {
            "key": actual_key,
            "summary": self.adf_to_text(fields.get("summary")).strip(),
            "description": description,
            "raw_description": raw_description,
            "status": self.adf_to_text((fields.get("status") or {}).get("name")),
            "issue_type": self.adf_to_text((fields.get("issuetype") or {}).get("name")),
            "url": f"{self._base_url}/browse/{actual_key}",
            "acceptance_criteria": self._unique(categorized_fields["acceptance_criteria"]),
            "business_rules": self._unique(categorized_fields["business_rules"]),
            "dependencies": self._unique(categorized_fields["dependencies"]),
            "additional_requirement_fields": named_fields,
        }

    @staticmethod
    def _raise_for_jira_response(response: httpx.Response, issue_key: str) -> None:
        JiraMCPIssueClient._raise_for_jira_response(response, issue_key)

    @classmethod
    def adf_to_text(cls, value: Any) -> str:
        return JiraMCPIssueClient.adf_to_text(value)

    @staticmethod
    def _field_category(field_name: str) -> str | None:
        return JiraMCPIssueClient._field_category(field_name)

    @classmethod
    def _split_description(cls, description: str) -> tuple[str, list[str], list[str]]:
        return JiraMCPIssueClient._split_description(description)

    @classmethod
    def _split_requirement_field(cls, value: str, category: str) -> list[str]:
        return JiraMCPIssueClient._split_requirement_field(value, category)

    @staticmethod
    def _split_statements(value: str) -> list[str]:
        return JiraMCPIssueClient._split_statements(value)

    @staticmethod
    def _unique(values: list[str]) -> list[str]:
        return JiraMCPIssueClient._unique(values)


class JiraMCPIssueClient:
    """Fetch Jira through local MCP and create issues through Jira REST."""

    def __init__(self, *, url: str = JIRA_MCP_URL, bearer_token: str = JIRA_MCP_BEARER_TOKEN):
        parsed = urlsplit(url.strip())
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise JiraClientError("JIRA_MCP_URL must target a local HTTP server.")
        self._url = url.strip()
        self._token = bearer_token.strip()

    def list_projects(self) -> list[dict[str, str]]:
        async def fetch() -> list[dict[str, str]]:
            transport = StreamableHttpTransport(
                self._url,
                headers={"Authorization": f"Bearer {self._token}"},
            )
            async with Client(transport) as client:
                result = await client.call_tool("list_projects", {})
            if result.is_error:
                raise JiraClientError("Local Jira MCP could not list projects.")
            for item in result.content:
                if getattr(item, "type", None) == "text":
                    payload = json.loads(item.text)
                    if isinstance(payload, list) and all(
                        isinstance(project, dict)
                        and isinstance(project.get("key"), str)
                        and isinstance(project.get("name"), str)
                        for project in payload
                    ):
                        return payload
            raise JiraClientError("Local Jira MCP returned an invalid project list.")

        try:
            return asyncio.run(fetch())
        except Exception:
            try:
                return JiraIssueClient().list_projects()
            except JiraClientError:
                raise
            except Exception as error:
                raise JiraClientError("Could not list Jira projects through MCP or direct Jira API.") from error

    def create_issue(
        self,
        project_key: str,
        summary: str,
        description: str,
        *,
        issue_type: str | None = "Task",
        acceptance_criteria: list[str] | None = None,
        idempotency_label: str | None = None,
    ) -> dict[str, Any]:
        return JiraIssueClient().create_issue(
            project_key,
            summary,
            description,
            issue_type=issue_type,
            acceptance_criteria=acceptance_criteria,
            idempotency_label=idempotency_label,
        )

    def update_issue(self, issue_key: str, summary: str, description: str) -> None:
        JiraIssueClient().update_issue(issue_key, summary, description)

    def fetch_issue_status(self, issue_key: str) -> dict[str, Any]:
        return JiraIssueClient().fetch_issue_status(issue_key)

    def fetch_issue(self, issue_key: str) -> dict[str, Any]:
        normalized_key = validate_story_id(issue_key)

        async def fetch() -> dict[str, Any]:
            transport = StreamableHttpTransport(
                self._url,
                headers={"Authorization": f"Bearer {self._token}"},
            )
            async with Client(transport) as client:
                result = await client.call_tool("get_issue", {"issue_key": normalized_key})
            if result.is_error:
                raise JiraClientError(f"Local Jira MCP could not read {normalized_key}.")
            for item in result.content:
                if getattr(item, "type", None) == "text":
                    payload = json.loads(item.text)
                    if isinstance(payload, dict) and payload.get("key") == normalized_key:
                        return payload
            raise JiraClientError("Local Jira MCP returned an invalid issue response.")

        try:
            return asyncio.run(fetch())
        except Exception:
            try:
                return JiraIssueClient().fetch_issue(normalized_key)
            except JiraClientError:
                raise
            except Exception as error:
                raise JiraClientError("Could not read the issue through MCP or direct Jira API.") from error

    @staticmethod
    def _raise_for_jira_response(
        response: httpx.Response,
        issue_key: str,
    ) -> None:
        if response.status_code in (401, 403):
            raise JiraClientError(
                f"Jira authentication or permission denied (HTTP {response.status_code})."
            )
        if response.status_code == 404:
            raise JiraClientError(
                f"Jira issue {issue_key} was not found or is not visible to the configured account."
            )
        if response.status_code >= 400:
            raise JiraClientError(
                f"Jira request failed with HTTP {response.status_code}; response content was omitted."
            )
        try:
            response.json()
        except ValueError as error:
            raise JiraClientError("Jira returned invalid JSON.") from error

    @classmethod
    def adf_to_text(cls, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return "\n".join(filter(None, (cls.adf_to_text(item) for item in value)))
        if not isinstance(value, dict):
            return str(value)
        if value.get("type") == "text":
            return str(value.get("text") or "")
        content = value.get("content")
        if isinstance(content, list):
            return "\n".join(filter(None, (cls.adf_to_text(item) for item in content)))
        for key in ("value", "name", "displayName", "text"):
            if key in value:
                return cls.adf_to_text(value[key])
        return ""

    @staticmethod
    def _field_category(field_name: str) -> str | None:
        if "acceptance criteria" in field_name or "acceptance criterion" in field_name:
            return "acceptance_criteria"
        if "business rule" in field_name:
            return "business_rules"
        if "dependenc" in field_name:
            return "dependencies"
        return None

    @classmethod
    def _split_description(cls, description: str) -> tuple[str, list[str], list[str]]:
        source_lines = [line for _, line in source_section_lines(description)]
        # Classify the derived segments without dropping narrative from their shared raw line.
        sections = parse_source_sections("", "\n".join(source_lines))
        criteria = [item.text for item in sections.acceptance_criteria]
        business_rules = [item.text for item in sections.business_rules]
        classified_lines = {
            int(match.group(1))
            for item in [*sections.acceptance_criteria, *sections.business_rules]
            for lineage in item.source_lineage
            if (match := re.search(r"\[(\d+)\]$", lineage))
        }
        if not sections.acceptance_criteria:
            story_context_complete = False
            section: str | None = None
            for line_number, line in enumerate(source_lines):
                cleaned = line.strip()
                heading = cleaned.rstrip(":").upper()
                if heading in {"ACCEPTANCE CRITERIA", "ACCEPTANCE CRITERION"}:
                    section = "acceptance_criteria"
                    continue
                if heading in {
                    "SUMMARY", "USER STORY", "BUSINESS OBJECTIVE", "DESCRIPTION",
                    "BUSINESS RULES", "BUSINESS RULE", "TEST-DATA CONTRACT",
                    "TEST DATA CONTRACT", "TEST DATA", "TECHNICAL EVIDENCE REQUIREMENTS",
                    "AUTOMATION REQUIREMENTS", "REPORTING REQUIREMENTS",
                    "OUT OF SCOPE", "LABELS", "PRIORITY", "DEPENDENCIES",
                    "AMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE",
                }:
                    section = heading
                    continue
                if re.match(r"^so that\b", cleaned, re.I):
                    story_context_complete = True
                    continue
                if section == "acceptance_criteria":
                    continue
                if (
                    story_context_complete
                    and section in {None, "USER STORY"}
                    and not re.match(r"^BR\s*\d+\s*[:.)-]", cleaned, re.I)
                ):
                    criteria.append(re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s*)", "", cleaned))
                    classified_lines.add(line_number)
                elif not section and re.match(r"^\s*(?:[-*]|\d+[.)])", cleaned):
                    criteria.append(re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s*)", "", cleaned))
                    classified_lines.add(line_number)

        headings = {
            "ACCEPTANCE CRITERIA",
            "ACCEPTANCE CRITERION",
            "BUSINESS RULES",
            "BUSINESS RULE",
            "TEST DATA",
            "TEST DATA CONTRACT",
            "TEST-DATA CONTRACT",
        }
        narrative = [
            line.strip()
            for line_number, line in enumerate(source_lines)
            if line.strip()
            and line_number not in classified_lines
            and line.strip().rstrip(":").upper() not in headings
        ]

        return (
            "\n".join(narrative),
            cls._unique(criteria),
            cls._unique(business_rules),
        )

    @classmethod
    def _split_requirement_field(cls, value: str, category: str) -> list[str]:
        sections = parse_source_sections("", value)
        parsed_values = (
            sections.acceptance_criteria
            if category == "acceptance_criteria"
            else sections.business_rules
        )
        if parsed_values:
            return [item.text for item in parsed_values]

        lines = [line.strip() for line in value.splitlines() if line.strip()]
        prefix = "AC" if category == "acceptance_criteria" else "BR"
        prefixed = [
            re.sub(rf"^{prefix}\s*\d+\s*[:.)-]\s*", "", line, flags=re.I)
            for line in lines
            if re.match(rf"^{prefix}\s*\d+\s*[:.)-]\s*", line, re.I)
        ]
        if prefixed:
            return prefixed
        if any(
            re.match(
                r"^(?:SUMMARY|USER STORY|BUSINESS OBJECTIVE|DESCRIPTION|"
                r"ACCEPTANCE CRITERIA|ACCEPTANCE CRITERION|BUSINESS RULES?|"
                r"TEST[- ]DATA(?: CONTRACT)?|TECHNICAL EVIDENCE REQUIREMENTS|"
                r"AUTOMATION REQUIREMENTS|REPORTING REQUIREMENTS|OUT OF SCOPE|"
                r"LABELS|PRIORITY|DEPENDENCIES)\s*:?\s*$",
                line,
                re.I,
            )
            for line in lines
        ):
            return []
        return cls._split_statements(value)

    @staticmethod
    def _split_statements(value: str) -> list[str]:
        return [
            cleaned
            for line in value.splitlines()
            if (cleaned := re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s*)", "", line).strip())
        ]

    @staticmethod
    def _unique(values: list[str]) -> list[str]:
        seen: set[str] = set()
        unique: list[str] = []
        for value in values:
            normalized = re.sub(r"^(?:AC|BR)\s*\d+\s*[:.)-]\s*", "", value, flags=re.I)
            normalized = re.sub(r"\W+", " ", normalized.casefold()).strip()
            if normalized not in seen:
                seen.add(normalized)
                unique.append(value)
        return unique
