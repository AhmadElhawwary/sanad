import random

from sanad.retrieve import RetrievalConfig, Retriever, edit_distance_at_most


def top(svc, q, k=1):
    return [(h.chunk.doc_title, h.chunk.heading) for h in svc.retriever.search(q, top_k=k)]


def test_spelling_variant_finds_the_rule(demo_service):
    title, heading = top(demo_service, "هل يختار طلاب الفرقة الاولي مقررات اختيارية")[0]
    assert heading == "العبء الدراسي"


def test_year_in_question_picks_the_right_policy_version(demo_service):
    assert "2025" in top(demo_service, "كم بدل الانتداب اليومي داخل المملكة حسب سياسة 2025؟")[0][0]
    assert "2024" in top(demo_service, "كم كان بدل الانتداب اليومي داخل المملكة في سياسة 2024؟")[0][0]


def test_typos_are_corrected_against_the_document_vocabulary(demo_service):
    r = demo_service.retriever
    assert r.correct(["waranty", "routr", "zzzzzz", "x3"]) == ["warranty", "router", "zzzzzz", "x3"]
    assert top(demo_service, "how do i reset the routr to factory setings")[0][1] == "Resetting to factory settings"


def test_signals_explain_each_hit(demo_service):
    hit = demo_service.retriever.search("How long is the Orbit X2 warranty?", top_k=1)[0]
    assert {"bm25", "ngram", "rrf", "coverage", "number_match"} <= set(hit.signals)


def test_index_follows_uploads_and_deletes(service):
    assert service.retriever.search("anything") == []
    info, _ = service.add_file("a.md", b"# Pets\n\nCats sleep sixteen hours a day.")
    assert top(service, "how long do cats sleep")[0][1] == "Pets"
    service.store.delete_document(info["id"])
    assert service.retriever.search("how long do cats sleep") == []


def test_baseline_config_still_works(demo_service):
    r = Retriever(demo_service.store, RetrievalConfig(normalize=False, stem=False, context_header=False,
                                                     ngrams=False, fuzzy=False, rerank=False))
    assert r.search("reset button", top_k=1)[0].chunk.heading == "Resetting to factory settings"


def _lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def test_banded_edit_distance_matches_full_levenshtein():
    rnd = random.Random(7)
    for _ in range(5000):
        a = "".join(rnd.choice("abc") for _ in range(rnd.randint(0, 7)))
        b = "".join(rnd.choice("abc") for _ in range(rnd.randint(0, 7)))
        for k in (1, 2):
            assert edit_distance_at_most(a, b, k) == (_lev(a, b) <= k), (a, b, k)
