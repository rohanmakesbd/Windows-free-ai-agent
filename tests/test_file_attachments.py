from app.core.file_attachments import FileAttachment, build_attachment_prompt, extract_file, extract_files


def test_text_and_image_attachments_have_explicit_prompt_blocks(tmp_path):
    text_path = tmp_path / "notes.txt"
    text_path.write_text("বাংলা নোট", encoding="utf-8")
    image_path = tmp_path / "diagram.png"
    image_path.write_bytes(b"not opened as OCR")

    text = extract_file(text_path)
    image = extract_file(image_path)

    assert text.kind == "text" and text.extracted_text == "বাংলা নোট"
    assert image.kind == "image" and image.extracted_text == ""
    prompt = build_attachment_prompt("এটা ব্যাখ্যা করুন", [text, image])
    assert "--- ফাইল: notes.txt ---" in prompt
    assert "--- ফাইল: diagram.png ---" in prompt
    assert "OCR করা হয়নি" in prompt
    assert prompt.endswith("এটা ব্যাখ্যা করুন")


def test_one_corrupt_or_missing_file_does_not_drop_other_files(tmp_path):
    good = tmp_path / "good.md"
    good.write_text("good", encoding="utf-8")
    result = extract_files([good, tmp_path / "missing.pdf"])

    assert [item["name"] for item in result["attachments"]] == ["good.md"]
    assert result["errors"] and "missing.pdf" in result["errors"][0]


def test_attachment_round_trip_keeps_the_file_metadata():
    original = FileAttachment("C:/notes.txt", "notes.txt", "text", "hello")
    assert FileAttachment.from_dict(original.to_dict()) == original
