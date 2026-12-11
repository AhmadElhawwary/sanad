from types import SimpleNamespace

from sanad.answer import ClaudeAnswerer, PracticeAnswerer, locate_quote


def test_practice_mode_answers_with_a_real_sentence_and_exact_offsets(demo_service):
    out = demo_service.ask("كم بدل الانتداب اليومي داخل المملكة حسب سياسة 2025؟")
    assert out["answerable"] and "450" in out["answer"]
    c = out["citations"][0]
    doc = demo_service.store.get_document(c["doc_id"])
    assert doc.text[c["start"]:c["end"]] == c["quote"]


def test_practice_mode_refuses_when_documents_dont_say(demo_service):
    for q in ["What is the capital of France?", "What is the warranty on the Orbit X3 router?",
              "ما بدل الانتداب في سياسة 2023؟"]:
        out = demo_service.ask(q)
        assert not out["answerable"], q
        assert out["citations"] == []


def test_refusal_is_in_the_language_of_the_question(demo_service):
    assert demo_service.ask("ما هي عاصمة المغرب؟")["answer"].startswith("لم أجد")
    assert demo_service.ask("Who won the 1998 World Cup?")["answer"].startswith("I couldn't")


def test_quiz_questions_in_a_document_are_not_answers(demo_service):
    out = demo_service.ask("ما مصدر الطاقة الذي يحرك دورة الماء؟")
    assert not out["answer"].rstrip().endswith("؟")
    assert "الشمس" in out["answer"]


def test_locate_quote_ignores_diacritics_variants_and_spacing():
    text = "مقدمة.  تُسخِّنُ الشمسُ مياهَ البحارِ   والمحيطاتِ. خاتمة"
    s, e = locate_quote("تسخن الشمس مياه البحار والمحيطات", text)
    assert text[s:e] == "تُسخِّنُ الشمسُ مياهَ البحارِ   والمحيطاتِ"
    assert locate_quote("الشمس تشرق من الغرب دائما", text) is None
    assert locate_quote("الشمس", text) is None  # too short to prove anything


# --- Claude answerer, with a fake client (no network) ---------------------------------


class FakeClient:
    def __init__(self, payloads, stop_reason="end_turn"):
        self.payloads = list(payloads)
        self.calls = []
        self.stop_reason = stop_reason
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kw):
        self.calls.append(kw)
        data = self.payloads.pop(0)
        parsed = kw["output_format"](**data) if data is not None else None
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=parsed)


def hits_for(svc, q):
    return svc.retriever.search(q, top_k=5)


def test_claude_answer_keeps_only_verified_citations(demo_service):
    hits = hits_for(demo_service, "How long should I hold the reset button?")
    real = "press and hold the reset button on the back of the router for 10 seconds"
    client = FakeClient([{"answerable": True, "answer": "Hold it for 10 seconds.",
                          "citations": [{"passage": 1, "quote": real},
                                        {"passage": 1, "quote": "hold the button for one full minute"},
                                        {"passage": 99, "quote": real}]}])
    ans = ClaudeAnswerer(client=client).answer("How long should I hold the reset button?", hits)
    assert ans.answerable and ans.answer == "Hold it for 10 seconds."
    assert len(ans.citations) == 1 and "10 seconds" in ans.citations[0].quote
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert "[1]" in call["messages"][0]["content"]


def test_claude_answer_with_made_up_quotes_becomes_a_refusal(demo_service):
    hits = hits_for(demo_service, "How long should I hold the reset button?")
    client = FakeClient([{"answerable": True, "answer": "About a minute.",
                          "citations": [{"passage": 1, "quote": "hold the button for one full minute"}]}])
    ans = ClaudeAnswerer(client=client).answer("How long should I hold the reset button?", hits)
    assert not ans.answerable and ans.citations == []
    assert ans.reason == "answer could not be matched to the documents"


def test_claude_not_answerable_and_model_refusal(demo_service):
    hits = hits_for(demo_service, "capital of France")
    no = FakeClient([{"answerable": False, "answer": "", "citations": []}])
    assert not ClaudeAnswerer(client=no).answer("What is the capital of France?", hits).answerable
    declined = FakeClient([None], stop_reason="refusal")
    assert ClaudeAnswerer(client=declined).answer("What is the capital of France?", hits).reason == "model declined"


def test_cross_language_question_searches_with_the_translation(service):
    service.add_file("hr.md", "# الإجازات\n\nيستحق الموظف إجازة سنوية مدتها واحد وعشرون يومًا (21 يومًا).".encode())
    quote = "يستحق الموظف إجازة سنوية مدتها واحد وعشرون يومًا (21 يومًا)."
    client = FakeClient([
        {"translation": "كم يوما مدة الإجازة السنوية؟"},
        {"answerable": True, "answer": "21 days a year.", "citations": [{"passage": 1, "quote": quote}]},
    ])
    service.answerer = ClaudeAnswerer(client=client)
    out = service.ask("How many days of annual leave do employees get?")
    assert out["queries"][1] == "كم يوما مدة الإجازة السنوية؟"
    assert out["answerable"] and out["citations"][0]["quote"] == quote
    assert out["mode"] == "claude"


def test_practice_answerer_without_refusal_always_answers(demo_service):
    a = PracticeAnswerer(demo_service.retriever, refuse=False)
    hits = hits_for(demo_service, "What is the capital of France?")
    assert a.answer("What is the capital of France?", hits).answerable
