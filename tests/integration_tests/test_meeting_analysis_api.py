from types import SimpleNamespace
from unittest.mock import patch

from app.schemas import ActionItem, MeetingAnalysis


def test_meeting_analysis_api_uses_deterministic_model(authenticated_client):
    result = SimpleNamespace(
        output=MeetingAnalysis(
            summary="The team reviewed the launch plan.",
            decisions=["Keep the launch date."],
            actions=[ActionItem(owner="Alex", action="Publish the checklist")],
        ),
        usage=SimpleNamespace(input_tokens=18, output_tokens=9, price=0.00003),
    )
    with patch(
        "app.analyze_meeting.get_llm_service",
        return_value=SimpleNamespace(analyze_meeting=lambda _text: result),
    ):
        response = authenticated_client.post(
            "/analyze-meeting",
            json={"meeting_text": "Review the launch plan; Alex publishes the checklist."},
        )

    assert response.status_code == 200
    assert response.json()["summary"] == result.output.summary
    assert response.json()["actions"][0]["owner"] == "Alex"
    assert response.json()["output_tokens"] == 9