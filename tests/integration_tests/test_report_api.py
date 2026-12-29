import uuid


def test_report_api_persists_revision_review_and_mock_send(authenticated_client):
    session_id = str(uuid.uuid4())
    headers = {"X-Session-ID": session_id}
    created = authenticated_client.post(
        "/reports",
        headers=headers,
        json={
            "project_id": "ALPHA",
            "title": "Integration report",
            "content": {"summary": "Verified integration data."},
            "complete": True,
        },
    )
    assert created.status_code == 201
    report_id = created.json()["id"]

    fetched = authenticated_client.get(f"/reports/{report_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["revisions"][0]["content"]["summary"] == "Verified integration data."

    updated = authenticated_client.put(
        f"/reports/{report_id}",
        headers=headers,
        json={
            "title": "Integration report revised",
            "content": {"summary": "Revision two."},
            "complete": True,
            "confirmed": True,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2

    reviewed = authenticated_client.post(
        f"/reports/{report_id}/revisions/2/review",
        headers=headers,
        json={"approve": True, "confirmed": True},
    )
    assert reviewed.status_code == 200
    sent = authenticated_client.post(
        f"/reports/{report_id}/send",
        headers=headers,
        json={"revision": 2, "confirmed": True},
    )
    assert sent.status_code == 200
    assert sent.json() == {"message": "Report sent successfully", "destination": "mock"}
    assert any(
        item["id"] == report_id for item in authenticated_client.get("/reports", headers=headers).json()
    )

    deleted = authenticated_client.delete(
        f"/reports/{report_id}?confirmed=true", headers=headers
    )
    assert deleted.status_code == 204