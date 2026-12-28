"""Ready-to-run examples shown in the interactive API documentation.

The story: client-501 asked for English in their first session and switches to Hindi in a later
one. The client-020 examples use the sample data.
"""

from typing import Any

SAVE_EXAMPLES: dict[str, dict[str, Any]] = {
    "language_update": {
        "summary": "A client changes their language (session 2)",
        "value": {
            "subject_ref": "client-501",
            "subject_name": "Asha Kumar",
            "category": "preferences",
            "content": "From now on, please speak to me in Hindi instead of English.",
            "metadata": {"channel": "chat"},
            "source": "support_chat",
            "session_id": "client-501-session-02",
            "importance": 0.7,
        },
    },
    "price_update": {
        "summary": "A price quote is revised (session 3)",
        "value": {
            "subject_ref": "client-501",
            "category": "case_facts",
            "content": "The price quote has been updated from Rs 52,000 to Rs 58,000.",
            "metadata": {"channel": "email"},
            "source": "email",
            "session_id": "client-501-session-03",
            "importance": 0.8,
        },
    },
}

SAVED_EXAMPLE: dict[str, Any] = {
    "event_id": "7c0f6d52-3b0e-4d0c-9a55-0d8a3f6f1b21",
    "subject_id": "b1a7c7de-52a4-4a7f-8a0e-5f3f2f6f9c10",
    "category": "preferences",
    "occurred_at": "2026-12-28T10:15:00Z",
    "expires_at": "2028-12-27T10:15:00Z",
}

RECALL_EXAMPLES: dict[str, dict[str, Any]] = {
    "sample_data_phone": {
        "summary": "Sample data: a phone number that changed (load the sample data first)",
        "value": {
            "subject_ref": "client-020",
            "query": "What is the client's phone number?",
            "limit": 2,
        },
    },
    "language_update": {
        "summary": "Preferred language (run the save example first)",
        "value": {
            "subject_ref": "client-501",
            "query": "Which language does the client prefer to speak?",
            "categories": ["preferences"],
            "limit": 3,
        },
    },
    "custom_weights": {
        "summary": "Sample data: count only meaning, ignoring age and importance",
        "value": {
            "subject_ref": "client-020",
            "query": "What price was the client quoted?",
            "limit": 3,
            "weights": {"meaning": 1.0, "recency": 0.0, "importance": 0.0},
        },
    },
}

# What the first recall example returns.
RECALLED_EXAMPLE: dict[str, Any] = {
    "subject_id": "81d6ea2b-9fb7-4e0d-81e9-7eb8aa5c6ffc",
    "weights": {"meaning": 0.6, "recency": 0.25, "importance": 0.15},
    "results": [
        {
            "event_id": "e073e9be-1ddb-482a-8d8a-773eb16377d2",
            "category": "contact_details",
            "content": "I have a new phone number, +91 00000 75107. The old one no longer works.",
            "metadata": {"dataset_key": "client-020/phone/v2"},
            "source": "synthetic",
            "session_id": "client-020-session-11",
            "occurred_at": "2026-11-12T15:17:35Z",
            "expires_at": "2027-11-12T15:17:35Z",
            "scores": {
                "meaning": 0.589,
                "recency": 0.838,
                "importance": 0.8,
                "combined_score": 0.683,
            },
        },
        {
            "event_id": "a9af8d99-2ad0-41b1-bf35-e4e614e0045a",
            "category": "contact_details",
            "content": "My phone number is +91 00000 89482.",
            "metadata": {"dataset_key": "client-020/phone/v1"},
            "source": "synthetic",
            "session_id": "client-020-session-01",
            "occurred_at": "2026-09-23T15:19:35Z",
            "expires_at": "2027-09-23T15:19:35Z",
            "scores": {
                "meaning": 0.6,
                "recency": 0.691,
                "importance": 0.8,
                "combined_score": 0.653,
            },
        },
    ],
}
