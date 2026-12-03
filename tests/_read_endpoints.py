"""Implemented Read_API endpoints, shared by CP-1 (task 2.10) and CP-2 (task 2.11).

Task 13.4 appends ``/api/v1/traces``. ``{trace_id}``/``{incident_id}`` are filled
per test.
"""

LIST_ENDPOINTS = ["/api/v1/overview", "/api/v1/overview/activity", "/api/v1/incidents"]
TRACE_ENDPOINTS = [
    "/api/v1/traces/{trace_id}",
    "/api/v1/traces/{trace_id}/events",
    "/api/v1/traces/{trace_id}/state",
]
INCIDENT_ENDPOINTS = ["/api/v1/incidents/{incident_id}"]
READ_ENDPOINTS = LIST_ENDPOINTS + TRACE_ENDPOINTS + INCIDENT_ENDPOINTS
