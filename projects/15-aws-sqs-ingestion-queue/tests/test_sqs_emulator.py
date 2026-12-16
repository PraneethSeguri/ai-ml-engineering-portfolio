import pytest
from src.sqs_emulator import create_app


@pytest.fixture
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_create_queue_returns_200(client):
    resp = client.put("/queues/ingestion")
    assert resp.status_code == 200
    assert resp.get_json()["created"] is True


def test_create_duplicate_queue_returns_409(client):
    client.put("/queues/ingestion")
    resp = client.put("/queues/ingestion")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == "QueueAlreadyExists"


def test_list_queues(client):
    client.put("/queues/a")
    client.put("/queues/b")
    resp = client.get("/queues")
    assert sorted(resp.get_json()["queues"]) == ["a", "b"]


def test_delete_queue(client):
    client.put("/queues/a")
    resp = client.delete("/queues/a")
    assert resp.status_code == 200
    assert client.get("/queues").get_json()["queues"] == []


def test_delete_missing_queue_returns_404(client):
    resp = client.delete("/queues/nope")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "AWS.SimpleQueueService.NonExistentQueue"


def test_send_and_receive_message_roundtrip(client):
    client.put("/queues/ingestion")
    send_resp = client.post("/queues/ingestion/messages", json={"body": "hello"})
    assert send_resp.status_code == 200
    assert "message_id" in send_resp.get_json()

    recv_resp = client.get("/queues/ingestion/messages?max=1")
    messages = recv_resp.get_json()["messages"]
    assert len(messages) == 1
    assert messages[0]["body"] == "hello"
    assert messages[0]["approximate_receive_count"] == 1


def test_send_to_missing_queue_returns_404(client):
    resp = client.post("/queues/nope/messages", json={"body": "hello"})
    assert resp.status_code == 404


def test_delete_message_roundtrip(client):
    client.put("/queues/ingestion")
    client.post("/queues/ingestion/messages", json={"body": "hello"})
    messages = client.get("/queues/ingestion/messages?max=1").get_json()["messages"]
    receipt = messages[0]["receipt_handle"]
    del_resp = client.delete(f"/queues/ingestion/messages/{receipt}")
    assert del_resp.status_code == 200
    # Now gone for good, not just invisible.
    attrs = client.get("/queues/ingestion/attributes").get_json()
    assert attrs["ApproximateNumberOfMessages"] == 0
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == 0


def test_delete_message_with_bad_receipt_handle_returns_400(client):
    client.put("/queues/ingestion")
    resp = client.delete("/queues/ingestion/messages/not-a-real-handle")
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "ReceiptHandleIsInvalid"


def test_change_message_visibility(client):
    client.put("/queues/ingestion", json={"visibility_timeout": 1000.0})
    client.post("/queues/ingestion/messages", json={"body": "hello"})
    messages = client.get("/queues/ingestion/messages?max=1").get_json()["messages"]
    receipt = messages[0]["receipt_handle"]
    resp = client.post(
        f"/queues/ingestion/messages/{receipt}/visibility",
        json={"visibility_timeout": 0.0},
    )
    assert resp.status_code == 200
    # With visibility lowered to 0, it should be receivable again right away.
    again = client.get("/queues/ingestion/messages?max=1").get_json()["messages"]
    assert len(again) == 1


def test_queue_attributes_reflect_counts(client):
    client.put("/queues/ingestion", json={"visibility_timeout": 1000.0})
    client.post("/queues/ingestion/messages", json={"body": "a"})
    client.post("/queues/ingestion/messages", json={"body": "b"})
    client.get("/queues/ingestion/messages?max=1")
    attrs = client.get("/queues/ingestion/attributes").get_json()
    assert attrs["ApproximateNumberOfMessages"] == 1
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == 1


def test_redrive_moves_poison_message_to_dlq(client):
    client.put("/queues/dlq")
    client.put(
        "/queues/main",
        json={"visibility_timeout": 0.0, "max_receive_count": 1, "dead_letter_queue_name": "dlq"},
    )
    client.post("/queues/main/messages", json={"body": "poison"})
    client.get("/queues/main/messages?max=1")  # first receive, count=1
    resp = client.post("/queues/main/redrive")
    assert resp.status_code == 200
    assert len(resp.get_json()["moved_message_ids"]) == 1
    dlq_messages = client.get("/queues/dlq/messages?max=1").get_json()["messages"]
    assert dlq_messages[0]["body"] == "poison"


def test_create_queue_with_unknown_dlq_name_returns_404(client):
    resp = client.put(
        "/queues/main", json={"dead_letter_queue_name": "does-not-exist"}
    )
    assert resp.status_code == 404
