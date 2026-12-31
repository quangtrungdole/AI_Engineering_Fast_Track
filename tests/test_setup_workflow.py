from app.initializers import setup_workflow


def test_main_seeds_demo_users_with_safety_evaluation_password(monkeypatch):
    calls = []
    monkeypatch.setenv("SAFE_EVAL_PASSWORD", "configured-test-password")
    monkeypatch.setattr(setup_workflow, "run_migrations", lambda: calls.append("migrate"))
    monkeypatch.setattr(
        setup_workflow,
        "seed_users",
        lambda *, password: calls.append(("seed", password)),
    )

    setup_workflow.main()

    assert calls == ["migrate", ("seed", "configured-test-password")]