from jarbin_toolkit_jartest import JarTest, Assertion

from sources.analysis.source import build_source_file, detect_file_kind, split_lines, visual_overflow_index, visual_width
from sources.enums import FileKind
from tests.JT.helpers import suite_exit_code


# ---------------------------------------------------------------------------
# File kinds
# ---------------------------------------------------------------------------

def JT_detect_file_kind() -> None:
    """
        File kinds come from the extension, and Makefiles from their name.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion(detect_file_kind("src/main.c") == FileKind.C, "invalid .c kind")
    Assertion(detect_file_kind("include/my.h") == FileKind.H, "invalid .h kind")
    Assertion(detect_file_kind("Makefile") == FileKind.MAKE, "invalid Makefile kind")
    Assertion(detect_file_kind("lib/rules.mk") == FileKind.MAKE, "invalid .mk kind")
    Assertion(detect_file_kind("README.md") == FileKind.OTHER, "invalid other kind")
    Assertion(detect_file_kind("src/main.cpp") == FileKind.OTHER, "a .cpp file is not C")


# ---------------------------------------------------------------------------
# Lines
# ---------------------------------------------------------------------------

def JT_split_lines_final_newline() -> None:
    """
        A final end of line does not create an extra empty line; each line keeps its own end of line.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(len(split_lines("a\n")), 1, "a final newline added a line")
    Assertion.eq(len(split_lines("a\n\n")), 2, "a blank last line was lost")
    Assertion.eq(len(split_lines("a")), 1, "a line without newline was lost")
    Assertion.eq(len(split_lines("")), 0, "an empty text has lines")
    lines = split_lines("a\r\nb\rc\n")
    Assertion.eq([line.eol for line in lines], ["\r\n", "\r", "\n"], "invalid ends of line")
    Assertion.eq([line.text for line in lines], ["a", "b", "c"], "invalid line texts")


def JT_split_lines_form_feed() -> None:
    """
        A form feed is not an end of line (unlike str.splitlines).

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(len(split_lines("a\fb\n")), 1, "a form feed split the line")


def JT_line_is_blank() -> None:
    """
        A line holding only spaces and tabs is blank.

        Returns
        ----------
        None
            Nothing.
    """
    lines = split_lines(" \t\nx\n\n")
    Assertion.eq([line.is_blank for line in lines], [True, False, True], "invalid blank detection")


def JT_visual_width_tabs() -> None:
    """
        A tab moves to the next tab stop.

        Returns
        ----------
        None
            Nothing.
    """
    Assertion.eq(visual_width("\tx", 8), 9, "invalid width after a leading tab")
    Assertion.eq(visual_width("ab\tx", 4), 5, "invalid width after a mid-line tab")
    Assertion.eq(visual_width("abc", 8), 3, "invalid width without tab")
    Assertion.eq(visual_overflow_index("abcdef", 8, 4), 4, "invalid overflow index")
    Assertion(visual_overflow_index("abc", 8, 4) is None, "a short line overflows")
    Assertion.eq(visual_overflow_index("\tx", 8, 4), 0, "a tab crossing the limit is not the overflow")


# ---------------------------------------------------------------------------
# Source files
# ---------------------------------------------------------------------------

def JT_build_source_file_utf8() -> None:
    """
        A UTF-8 file is decoded, its BOM removed and flagged; positions count code points.

        Returns
        ----------
        None
            Nothing.
    """
    source = build_source_file("a.c", b"\xef\xbb\xbfint \xc3\xa9t\xc3\xa9;\nx\n")
    Assertion(source.has_bom, "BOM not detected")
    Assertion(not source.decode_error, "valid UTF-8 flagged")
    Assertion.eq(source.lines[0].text, "int été;", "invalid decoded text")
    Assertion.eq(source.position(source.text.index("x")), (2, 1), "invalid position")
    Assertion.eq(source.char_offset_of_byte(len(b"\xef\xbb\xbfint \xc3\xa9")), 5, "invalid byte to char offset")


def JT_build_source_file_invalid_utf8() -> None:
    """
        Invalid UTF-8 never fails: it is kept with surrogateescape and flagged.

        Returns
        ----------
        None
            Nothing.
    """
    source = build_source_file("a.c", b"int \xff;\n")
    Assertion(source.decode_error, "invalid UTF-8 not flagged")
    Assertion.eq(len(source.lines), 1, "invalid lines")
    Assertion(source.is_c_like, "a .c file with invalid UTF-8 is not analysed")


def JT_build_source_file_binary_and_skipped() -> None:
    """
        Binary files and skipped files have no text and are not analysed.

        Returns
        ----------
        None
            Nothing.
    """
    binary = build_source_file("a.o", b"\x7fELF\0\0")
    Assertion(binary.binary and binary.text == "" and not binary.lines, "invalid binary file")
    skipped = build_source_file("big.c", b"", skipped="too large")
    Assertion(not skipped.is_c_like, "a skipped file is analysed")
    Assertion.eq(skipped.skipped, "too large", "invalid skip reason")


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Test group of sources/analysis/source.py.
JTT_JCCS_ANALYSIS_Source: JarTest = JarTest()
JTT_JCCS_ANALYSIS_Source.fetch()

if __name__ == "__main__":
    JTT_EXIT_CODE: int = JTT_JCCS_ANALYSIS_Source.run()
    raise SystemExit(JTT_EXIT_CODE or suite_exit_code(JTT_JCCS_ANALYSIS_Source))
