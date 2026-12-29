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
            "fact_key": "preferred_language",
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
            "fact_key": "price_quote",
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
    "superseded_event_ids": ["2f5b8a4e-6d1c-4b39-8a77-3c9e1d0f5a62"],
    "superseded_by_event_id": None,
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
        "summary": "Sample data: count only meaning, ignoring everything else",
        "value": {
            "subject_ref": "client-020",
            "query": "What price was the client quoted?",
            "limit": 3,
            "weights": {"meaning": 1.0, "recency": 0.0, "importance": 0.0, "strength": 0.0},
        },
    },
}

# What the first recall example returns.
RECALLED_EXAMPLE: dict[str, Any] = {
    "subject_id": "1f69a1d3-4565-49cc-817d-dd2423836707",
    "weights": {"meaning": 0.55, "recency": 0.2, "importance": 0.15, "strength": 0.1},
    "results": [
        {
            "memory_type": "event",
            "event_id": "e3f9e715-1d66-4c38-88e5-aa0093b73653",
            "summary_id": None,
            "source_event_ids": ["e3f9e715-1d66-4c38-88e5-aa0093b73653"],
            "category": "contact_details",
            "content": "I have a new phone number, +91 00000 75107. The old one no longer works.",
            "metadata": {"dataset_key": "client-020/phone/v2"},
            "source": "synthetic",
            "session_id": "client-020-session-11",
            "occurred_at": "2026-11-13T16:52:16Z",
            "expires_at": "2027-11-13T16:52:16Z",
            "superseded": False,
            "superseded_by_event_id": None,
            "superseded_reason": None,
            "matched_through_event_id": "c7e3d900-9888-4ef7-b2cf-d560d83835f7",
            "scores": {
                "meaning": 0.6,
                "recency": 0.838,
                "importance": 0.8,
                "strength": 1.0,
                "combined_score": 0.718,
            },
        },
        {
            "memory_type": "event",
            "event_id": "c7e3d900-9888-4ef7-b2cf-d560d83835f7",
            "summary_id": None,
            "source_event_ids": ["c7e3d900-9888-4ef7-b2cf-d560d83835f7"],
            "category": "contact_details",
            "content": "My phone number is +91 00000 89482.",
            "metadata": {"dataset_key": "client-020/phone/v1"},
            "source": "synthetic",
            "session_id": "client-020-session-01",
            "occurred_at": "2026-09-24T16:54:16Z",
            "expires_at": "2027-09-24T16:54:16Z",
            "superseded": True,
            "superseded_by_event_id": "e3f9e715-1d66-4c38-88e5-aa0093b73653",
            "superseded_reason": "similar_text",
            "matched_through_event_id": None,
            "scores": {
                "meaning": 0.6,
                "recency": 0.691,
                "importance": 0.8,
                "strength": 1.0,
                "combined_score": 0.688,
            },
        },
    ],
}
