from sanad.textproc import Analyzer, char_ngrams, clean_extracted, detect_language, light_stem, normalize, split_sentences

A = Analyzer()


def test_hamza_alef_and_ya_variants_meet():
    assert A.terms("الفرقة الأولى") == A.terms("الفرقه الاولي") == A.terms("الفِرْقَةُ الأُولَى")


def test_diacritics_and_tatweel_are_ignored():
    assert normalize("دَوْرَةُ المـــاءِ") == normalize("دورة الماء")


def test_arabic_indic_digits_become_ascii():
    assert A.terms("١٣٦ ساعة")[0] == "136"
    assert normalize("۲۰۲۵") == "2025"


def test_pdf_presentation_forms_are_repaired():
    # Many PDFs store Arabic as presentation forms; NFKC turns them back into letters.
    assert clean_extracted("ﺍﻟﻤﻜﺘﺒﺔ") == "المكتبة"


def test_light_stemmer_strips_clitics_but_keeps_short_words():
    assert light_stem("بالمكتبه") == "مكتب"
    assert light_stem("وال") == "وال"  # too short to strip
    assert light_stem("batteries") == "battery"
    assert light_stem("x2") == "x2"


def test_codes_and_decimals_are_single_tokens():
    assert A.terms("Orbit X2 at 192.168.8.1, GPA 3.5") == ["orbit", "x2", "at", "192.168.8.1", "gpa", "3.5"]


def test_stopwords_are_removed_from_content_terms_only():
    assert A.content_terms("ما مدة الاستعارة؟") == ["مده", "استعار"]
    assert "ما" in A.terms("ما مدة الاستعارة؟")


def test_sentences_split_on_arabic_question_mark_and_lines():
    text = "ما مصدر الطاقة؟ الشمس هي المصدر. ثانيًا\nسطر جديد"
    spans = split_sentences(text)
    assert [text[s:e] for s, e in spans] == ["ما مصدر الطاقة؟", "الشمس هي المصدر.", "ثانيًا", "سطر جديد"]


def test_sentence_offsets_are_relative_to_base():
    assert split_sentences("abc. def", base_offset=10) == [(10, 14), (15, 18)]


def test_language_detection():
    assert detect_language("كم يوما مدة الاجازة") == "ar"
    assert detect_language("How long is the warranty?") == "en"
    assert detect_language("") == "en"


def test_char_ngrams_share_most_grams_across_prefixes():
    a, b = set(char_ngrams("التكاثف")), set(char_ngrams("تكاثف"))
    assert len(a & b) / len(b) > 0.5
