"""Entries typed on the khata, without the mic."""
import pytest


def customer(phone, name="Ramesh"):
    return next(c for c in phone.get("/api/customers").json() if c["name"] == name)


def item(phone, name):
    return next(p for p in phone.get("/api/products").json() if p["name"] == name)


def test_customer_pays_part_then_settles(phone):
    path = f"/api/customers/{customer(phone)['id']}/paid"
    assert phone.post(path, json={"amount": 200}).json()["say_en"] == "Saved. Ramesh now owes ₹1,000."
    phone.post(path, json={"amount": 1000})
    assert phone.owed("Ramesh") == 0
    refused = phone.post(path, json={"amount": 1}).json()
    assert refused["status"] == "refused" and phone.owed("Ramesh") == 0
    assert phone.post(path, json={"amount": 0}).status_code == 422


def test_more_of_an_item_and_a_new_one(phone):
    rice = item(phone, "Rice")
    phone.post("/api/stock", json={"product_id": rice["id"], "quantity": 2.5, "amount": 100})
    assert item(phone, "Rice")["stock"] == rice["stock"] + 2.5
    new = {"name": "gud", "unit": "kg", "quantity": 5, "amount": 300}
    assert phone.post("/api/stock", json=new).json()["say_en"] == "Saved. 5 kg of Gud now in stock."
    phone.post("/api/stock", json=new)  # The same name is the same item.
    assert (item(phone, "Gud")["stock"], item(phone, "Gud")["cost"]) == (10, 60)
    assert phone.post("/api/stock", json={**new, "unit": "packet"}).json()["status"] == "refused"


@pytest.mark.parametrize("body", [{"quantity": 5}, {"name": "Gud", "quantity": 5},
                                  {"product_id": 1, "quantity": 0}, {"name": " ", "unit": "kg", "quantity": 1}])
def test_incomplete_stock_is_not_saved(phone, body):
    assert phone.post("/api/stock", json=body).status_code == 422


def test_other_shops_are_out_of_reach(phone, new_phone):
    other = new_phone()
    for path, body in [(f"/api/customers/{customer(phone)['id']}/paid", {"amount": 5}),
                       ("/api/stock", {"product_id": item(phone, "Rice")["id"], "quantity": 1})]:
        assert other.post(path, json=body).json()["status"] == "refused"


def test_typed_entry_replaces_a_waiting_one_and_joins_the_conversation(phone):
    phone.post("/api/language", json={"language": "hi-IN"})
    phone.say("Ramesh ne 500 ka udhaar liya")
    phone.post(f"/api/customers/{customer(phone)['id']}/paid", json={"amount": 200})
    phone.say("haan")
    assert phone.owed("Ramesh") == 1000
    texts = [m["text"] for m in phone.get("/api/conversation").json()["messages"]]
    assert "रमेश से ₹200 मिले" in texts


def last(phone):
    return phone.get("/api/transactions").json()[0]


def test_editing_keeps_the_old_entry_and_the_comment(phone):
    phone.confirm(phone.say("Ramesh ne 500 ka udhaar liya"))
    path = f"/api/transactions/{last(phone)['id']}"
    phone.post(f"{path}/ask-customer", json={"language": "hi-IN"})
    phone.post(f"{path}/customer-answer", json={"agreed": True})
    phone.post(f"{path}/change", json={"amount": 500, "note": "For Diwali"})
    entry = last(phone)  # Only a comment: the same entry, still agreed.
    assert (entry["number"], entry["note"], entry["customer_answer"]) == (1, "For Diwali", "agreed")
    phone.post(f"{path}/change", json={"amount": 300, "note": "It was 300"})
    new, old = phone.get("/api/transactions").json()
    assert (new["amount"], new["note"], new["customer_answer"]) == (300, "It was 300", None)
    assert (old["amount"], old["status"], old["note"]) == (500, "undone", "For Diwali")
    assert new["created_at"] == old["created_at"] and phone.owed("Ramesh") == 1500
    assert phone.get("/api/audit").json()[0]["heard"] == "Corrected entry 1"


def test_editing_stock(phone):
    before = item(phone, "Rice")["stock"]
    phone.post("/api/stock", json={"product_id": item(phone, "Rice")["id"], "quantity": 5, "note": "Gupta traders"})
    assert last(phone)["note"] == "Gupta traders"
    phone.post(f"/api/transactions/{last(phone)['id']}/change", json={"quantity": 2})
    assert item(phone, "Rice")["stock"] == before + 2


def test_an_edit_that_breaks_the_records_changes_nothing(phone):
    path = f"/api/customers/{customer(phone)['id']}/paid"
    phone.post(path, json={"amount": 200, "note": "Cash"})
    reply = phone.post(f"/api/transactions/{last(phone)['id']}/change", json={"amount": 9000}).json()
    assert reply["status"] == "refused"
    assert phone.owed("Ramesh") == 1000 and last(phone)["status"] == "posted"
