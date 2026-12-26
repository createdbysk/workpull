# Metrics JSON schema

One JSON document. The only contract between a feeder system and these
charts.

```json
{
  "lead_time": {
    "tickets": [
      {
        "id": "70",
        "started_at": "2026-12-20T00:00:00Z",
        "completed_at": "2026-12-20T03:00:00Z",
        "lead_time_seconds": 10800,
        "lane": "Standard",
        "type": "feature"
      }
    ]
  }
}
```

- One entry per completed work item. Incomplete items carry no entry.
- `started_at`, `completed_at`: ISO 8601 UTC.
- `lead_time_seconds`: elapsed seconds, commitment to delivery.
- `lane`, `type`: optional category names.
