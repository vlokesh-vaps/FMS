import pymupdf as fitz

from app.pdf_ops import compress, extract_text, merge, parse_page_ranges, rotate


def make_pdf(pages=2):
    document = fitz.open()
    for index in range(pages):
        page = document.new_page()
        page.insert_text((72, 72), f"Page {index + 1}")
    data = document.tobytes()
    document.close()
    return data


def test_merge_and_extract_text():
    result = merge([make_pdf(1), make_pdf(2)])
    text, pages = extract_text(result.content)
    assert pages == 3
    assert "Page 1" in text


def test_ranges_and_rotation():
    assert parse_page_ranges("1-2, 4", 5) == [0, 1, 3]
    result = rotate(make_pdf(1), 90)
    document = fitz.open(stream=result.content, filetype="pdf")
    assert document[0].rotation == 90
    document.close()


def test_compress_returns_valid_pdf():
    result = compress(make_pdf())
    document = fitz.open(stream=result.content, filetype="pdf")
    assert len(document) == 2
    document.close()
