import io
import re
from io import BytesIO
import base64
import pypdf
from bs4 import BeautifulSoup
from pdf2image import convert_from_bytes

# MN/WA-style engrossed bill margin refs ("1.9", "4.5") left in by pypdf.
# Only strip at line starts so statute cites ("section 299A.85") and amounts
# ("2.5 million") mid-sentence are preserved.
_PAGE_LINE_MARKER = re.compile(r"(?m)^[ \t]*\d{1,3}\.\d{1,2}[ \t]+")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)
_SECTIONISH = re.compile(r"^(ARTICLE|SECTION|CHAPTER|TITLE|PART|SUBDIVISION)\b", re.I)


def _join_wrapped_lines(text: str) -> str:
    """Rejoin PDF hard wraps so quotes are clauses, not one margin line each."""
    out: list[str] = []
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            out.append("")
            continue
        if (
            out
            and out[-1]
            and not out[-1].endswith((".", "?", "!", ":", ";"))
            and not _SECTIONISH.match(line)
        ):
            out[-1] = f"{out[-1]} {line}"
        else:
            out.append(line)
    return "\n".join(out)


def clean_extracted_legislative_text(text: str) -> str:
    """Normalize PDF/HTML extraction artifacts before cache, LLM, and quote repair.

    Strips engrossed-bill page.line markers, zero-width chars, soft hyphenation,
    joins wrapped lines, and collapses excess blank lines. Safe for mid-sentence
    decimals and statute cites.
    """
    if not text:
        return ""
    cleaned = str(text).translate(_ZERO_WIDTH).replace("\xa0", " ")
    cleaned = re.sub(r"-\s*\n\s*", "", cleaned)
    cleaned = _PAGE_LINE_MARKER.sub("", cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = _join_wrapped_lines(cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


class DocumentProcessor:
    def __init__(self, llm_provider=None):
        self.llm_provider = llm_provider

    def _get_provider(self):
        if self.llm_provider is None:
            from llm.factory import get_llm_provider
            return get_llm_provider()
        return self.llm_provider

    @staticmethod
    def decode_base64(data, encoding="utf-8"):
        decoded_bytes = base64.b64decode(data)
        try:
            decoded_bytes.decode(encoding)
        except UnicodeDecodeError:
            try:
                decoded_bytes.decode("latin-1")
            except UnicodeDecodeError:
                raise ValueError("Base64 data could not be decoded with utf-8 or latin-1 encoding.")
        if isinstance(decoded_bytes, str):
            raise TypeError("Decoded data is a string, expected a bytes-like object.")
        return base64.b64decode(data)

    def extract_text_from_pdf(self, pdf_data):
        llm = self._get_provider()
        try:
            pdf_stream = io.BytesIO(pdf_data)
            pdf_reader = pypdf.PdfReader(pdf_stream)
            decoded_text = ""
            for page in pdf_reader.pages:
                text = page.extract_text()
                if text:
                    decoded_text += text + "\n"
            if decoded_text.strip():
                return clean_extracted_legislative_text(decoded_text)
            print("No selectable text found in PDF. Falling back to vision OCR...")
            return self.extract_text_with_vision(pdf_data, llm)
        except Exception as e:
            print(f"Error during text extraction: {e}. Falling back to vision OCR...")
            return self.extract_text_with_vision(pdf_data, llm)

    def strip_html_tags(self, html_content):
        soup = BeautifulSoup(html_content, "html.parser")
        return clean_extracted_legislative_text(soup.get_text())

    @staticmethod
    def convert_pdf_to_images(pdf_data):
        return convert_from_bytes(pdf_data)

    @staticmethod
    def encode_images_to_base64(images):
        encoded_images = []
        for image in images:
            buffer = BytesIO()
            image.save(buffer, format="JPEG")
            encoded_images.append(base64.b64encode(buffer.getvalue()).decode("utf-8"))
        return encoded_images

    def extract_text_with_vision(self, pdf_data, llm_provider):
        try:
            images = self.convert_pdf_to_images(pdf_data)
            encoded_images = self.encode_images_to_base64(images)
            extracted_text = ""
            for page_num, img_data in enumerate(encoded_images, start=1):
                prompt = (
                    f"You are an OCR tool. Extract all text from this document page (page {page_num}). "
                    "Return only the extracted text with no commentary."
                )
                response = llm_provider.complete_vision(prompt, img_data)
                extracted_text += f"Page {page_num}:\n{response}\n\n"
            return clean_extracted_legislative_text(extracted_text)
        except Exception as e:
            return f"Error during OCR processing: {e}"
