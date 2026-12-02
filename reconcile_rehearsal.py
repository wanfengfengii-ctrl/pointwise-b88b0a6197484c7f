import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from unittest.mock import patch

import screen.next_card as screen_route
from tests.support import LectureClient, card_details


CASES_PATH = Path(__file__).with_name("examples") / "reconcile.json"


def equal(actual, expected):
    if actual != expected:
        raise AssertionError(f"Expected {expected!r}, got {actual!r}")


def next_request(name, number):
    return dict(lecture_id=name, screen_id="main", request_id=f"{name}.{number}")


def display(client, name, number):
    result = client.call("next", **next_request(name, number))
    equal(result["status"], "displayed")
    return result["receipt"]


def prepare(client, cases, name):
    case = cases[name]
    client.call("register", lecture_id=name, title=name)
    draft = client.call("draft", lecture_id=name, terms=case["terms"])
    client.call("open", lecture_id=name, draft_id=draft["draft_id"])
    for chunk_no, words in enumerate(case["chunks"], 1):
        client.call("append", lecture_id=name, chunk_no=chunk_no, words=words)
    client.call("end", lecture_id=name)
    receipts = [display(client, name, i) for i in range(1, case["shown"] + 1)]
    change = dict(lecture_id=name, request_id=f"{name}.edit", chunk_no=1, words=case["words"])
    return draft["draft_id"], receipts, change


def seal(client, name):
    closed = client.call("close", lecture_id=name)
    return client.call("archive", archive_id=closed["archive_id"])


@contextmanager
def held_next_write(request_id):
    # This pause is for rehearsing the frozen service.
    entered, resume = Event(), Event()
    original_commit = screen_route.commit_display

    def intercept(db, lecture_id, screen_id, incoming_id, expected, card):
        if incoming_id == request_id:
            entered.set()
            if not resume.wait(8):
                raise TimeoutError("Rehearsal did not release the display request")
        return original_commit(db, lecture_id, screen_id, incoming_id, expected, card)

    with patch.object(screen_route, "commit_display", intercept):
        try:
            yield entered, resume
        finally:
            resume.set()


def baseline(client, cases):
    draft, receipts, change = prepare(client, cases, "unique")
    equal([card_details(item) for item in receipts], [("导语", 1, 1, 1), ("正文", 2, 2, 2)])
    preview = client.call("preview", draft_id=draft, words=["A", "B", "C", "D"])["cards"]
    equal([(c["text"], c["first_word"], c["last_word"]) for c in preview],
          [("导语", 1, 2), ("C", 3, 3), ("D", 4, 4)])
    with ThreadPoolExecutor(max_workers=1) as worker:
        with held_next_write("unique.3") as (entered, resume):
            pending = worker.submit(display, client, "unique", 3)
            equal(entered.wait(3), True)
            status, error = client.exchange("reconcile", **change)
            equal((status, error["error"]["code"]), (404, "unknown_route"))
            resume.set()
            last = pending.result(timeout=5)
    equal(card_details(last), ("D", 3, 3, 3))
    archive = seal(client, "unique")
    equal(archive["final_word"], 3)
    equal([card_details(item) for item in archive["cards"]],
          [("导语", 1, 1, 1), ("正文", 2, 2, 2), ("D", 3, 3, 3)])
    equal(archive["cards"][1]["origins"][0]["words"], ["E"])
    return {"reconcile_status": status, "first_receipts": receipts, "preview": preview, "archive": archive}


def status_of(client, change):
    return client.call("reconcile-status", lecture_id=change["lecture_id"], reconcile_id=change["request_id"])


def confirmation(change, sequence, ends):
    return dict(lecture_id=change["lecture_id"], reconcile_id=change["request_id"],
                request_id=change["lecture_id"] + ".confirm", sequence=sequence, ends=ends)


def ensure_fixed(client, change, ends):
    state = status_of(client, change)
    if state["policy"] == "editor":
        client.call("reconcile-confirm", **confirmation(change, state["sequence"], ends))
    else:
        equal(state["policy"], "immediate")
    equal(status_of(client, change)["ends"], ends)


def verify_archive(client, name, receipts, ends):
    archive = seal(client, name)
    equal(archive["final_word"], ends[-1])
    equal([c["receipt"] for c in archive["cards"]], receipts)
    equal([card_details(c) for c in archive["cards"]], [
        (receipt["text"], start + 1, end, i)
        for i, (receipt, start, end) in enumerate(zip(receipts, [0] + ends, ends), 1)
    ])
    return archive


def check_unique(client, cases):
    _, receipts, change = prepare(client, cases, "unique")
    equal(client.exchange("reconcile", **{**change, "words": ["A", "B", "F"]})[0], 409)
    equal(client.call("view", lecture_id="unique", screen_id="main")["sequence"], 2)
    equal(client.exchange("reconcile", discard_body=True, **change)[0], 200)
    client.restart()
    accepted = client.call("reconcile", **change)
    equal(accepted["sequence"], 2)
    state = status_of(client, change)
    equal((state["original_words"], state["words"], state["final_word"]),
          (["A", "E"], ["A", "B", "C"], 4))
    equal(client.exchange("close", lecture_id="unique")[0], 202)
    ensure_fixed(client, change, [1, 3])
    equal(display(client, "unique", 2), receipts[1])
    last = display(client, "unique", 3)
    equal(card_details(last), ("D", 4, 4, 3))
    archive = verify_archive(client, "unique", receipts + [last], [1, 3, 4])
    equal(archive["cards"][1]["origins"], [dict(chunk_no=1, first_in_chunk=2, last_in_chunk=3,
                                                first_word=2, last_word=3, words=["B", "C"])])
    client.restart()
    equal(client.call("reconcile", **change), accepted)
    equal(client.exchange("reconcile", **{**change, "words": ["A"]})[0], 409)
    equal(client.call("receipt", request_id="unique.2")["receipt"], receipts[1])
    equal(client.call("archive", archive_id=archive["archive_id"]), archive)
    return archive


def check_ambiguity(client, cases, name, same_text):
    _, receipts, change = prepare(client, cases, name)
    accepted = client.call("reconcile", **change)
    if accepted["policy"] == "immediate":
        if accepted["ends"] not in ([1], [2]):
            raise AssertionError(f"Ineligible first boundary: {accepted!r}")
        short = accepted["ends"] == [1]
        middle = display(client, name, 2)
        text = "同文" if same_text else ("补述" if short else "尾声")
        equal(card_details(middle), (text, 2 if short else 3, 3, 2))
        tail = display(client, name, 3)
        return verify_archive(client, name, receipts + [middle, tail], accepted["ends"] + [3, 4])

    equal(accepted["policy"], "editor")
    equal(accepted["ends"], None)
    equal(sorted(status_of(client, change)["choices"][0]), [[1, 1], [1, 2]])
    if not same_text:
        equal(client.exchange("next", **next_request(name, 2)), (202, {"status": "waiting", "receipt": None}))
        equal(client.call("receipt", request_id=f"{name}.2")["receipt"], None)
        ensure_fixed(client, change, [2])
        middle = display(client, name, 2)
        equal(card_details(middle), ("尾声", 3, 3, 2))
        tail = display(client, name, 3)
    else:
        middle = display(client, name, 2)
        equal(card_details(middle), ("同文", None, None, 2))
        equal(sorted(status_of(client, change)["choices"][1]), [[2, 3], [3, 3]])
        equal(display(client, name, 2), middle)
        tail = display(client, name, 3)
        equal(client.call("next", **next_request(name, 4))["status"], "done")
        equal(client.exchange("close", lecture_id=name)[0], 202)
        equal(client.exchange("reconcile-confirm", **confirmation(change, 1, [2]))[0], 409)
        equal(sorted(status_of(client, change)["choices"][0]), [[1, 1], [1, 2]])
        confirm = confirmation(change, 3, [2, 3, 4])
        first_confirmation = client.call("reconcile-confirm", **confirm)
        client.restart()
        equal(client.call("reconcile-confirm", **confirm), first_confirmation)
        equal(display(client, name, 2), middle)
    return verify_archive(client, name, receipts + [middle, tail], [2, 3, 4])


def check_overlap(client, cases):
    name = "overlap"
    _, receipts, change = prepare(client, {name: cases["ambiguous"]}, name)
    gate = Barrier(2)

    def send(route, fields):
        gate.wait(timeout=3)
        return client.exchange(route, **fields)

    with ThreadPoolExecutor(max_workers=2) as pool:
        play = pool.submit(send, "next", next_request(name, 2))
        edit = pool.submit(send, "reconcile", change)
        code, accepted = edit.result(timeout=8)
        playback = play.result(timeout=8)
    equal(code, 200)
    if accepted["sequence"] == 2:
        equal(playback[0], 200)
        middle = playback[1]["receipt"]
        equal(card_details(middle), ("尾声", 2, 2, 2))
        ensure_fixed(client, change, [2, 3])
        prefix = [2]
    else:
        equal(accepted["sequence"], 1)
        if accepted["policy"] == "editor":
            equal(playback, (202, {"status": "waiting", "receipt": None}))
            ensure_fixed(client, change, [2])
            middle = display(client, name, 2)
            prefix = [2]
        else:
            equal(playback[0], 200)
            middle = playback[1]["receipt"]
            prefix = accepted["ends"]
            if prefix not in ([1], [2]):
                raise AssertionError(f"Ineligible boundary: {prefix!r}")
        expected = ("补述", 2, 3, 2) if prefix == [1] else ("尾声", 3, 3, 2)
        equal(card_details(middle), expected)
    equal(display(client, name, 2), middle)
    tail = display(client, name, 3)
    return verify_archive(client, name, receipts + [middle, tail], prefix + [3, 4])


def feature(client, cases):
    archives = {"unique": check_unique(client, cases)}
    archives["ambiguous"] = check_ambiguity(client, cases, "ambiguous", False)
    archives["equal"] = check_ambiguity(client, cases, "equal", True)
    _, receipts, change = prepare(client, cases, "shrink")
    client.call("reconcile", **change)
    ensure_fixed(client, change, [1, 2])
    last = display(client, "shrink", 3)
    equal(card_details(last), ("D", 3, 3, 3))
    equal(display(client, "shrink", 2), receipts[1])
    archives["shrink"] = verify_archive(client, "shrink", receipts + [last], [1, 2, 3])
    archives["overlap"] = check_overlap(client, cases)
    return archives


def main():
    parser = argparse.ArgumentParser(description="Rehearse caption reconciliation over loopback HTTP")
    parser.add_argument("--feature", action="store_true")
    args = parser.parse_args()
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    with TemporaryDirectory() as directory:
        with LectureClient(Path(directory) / "rehearsal.sqlite3") as client:
            report = (feature if args.feature else baseline)(client, cases)
    print("RECONCILE_REHEARSAL " + json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
